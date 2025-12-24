import json
import re
from datetime import date, timedelta

from django.shortcuts import render
from django.db.models import Q
from django.views.generic.base import View
from django.http import HttpResponse
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone

from utils.mixin_utils import LoginRequiredMixin
from rbac.models import Menu
from .models import WorkOrder, WorkOrderRecord, WorkOrderSlaRule
from .forms import WorkOrderCreateForm, WorkOrderUpdateForm, WorkOrderRecordForm, WorkOrderRecordUploadForm, WorkOrderRecordUploadForm, WorkOrderProjectUploadForm
from adm.models import Customer
from rbac.models import Role

from utils.toolkit import ToolKit, SendMessage
User = get_user_model()


def _get_sla_rule_for_workorder(work_order):
    """根据客户和工单类型获取最匹配的 SLA 规则。"""
    rules = WorkOrderSlaRule.objects.filter(is_active=True)
    if not rules.exists():
        return None

    # 1. 客户 + 类型
    rule = rules.filter(customer=work_order.customer, work_order_type=work_order.type).first()
    if rule:
        return rule

    # 2. 仅类型
    rule = rules.filter(customer__isnull=True, work_order_type=work_order.type).first()
    if rule:
        return rule

    # 3. 仅客户
    rule = rules.filter(customer=work_order.customer, work_order_type__isnull=True).first()
    if rule:
        return rule

    # 4. 全局规则
    return rules.filter(customer__isnull=True, work_order_type__isnull=True).first()


def get_workorder_sla_status(work_order):
    """计算工单的 SLA 状态（基于解决时间 SLA）。"""
    rule = _get_sla_rule_for_workorder(work_order)
    if not rule or rule.resolve_limit_hours <= 0 or not work_order.add_time:
        return {'level': 'none', 'label': ''}

    start_time = work_order.add_time
    now = timezone.now()
    deadline = start_time + timedelta(hours=rule.resolve_limit_hours)
    total_seconds = (deadline - start_time).total_seconds()
    if total_seconds <= 0:
        return {'level': 'none', 'label': ''}

    # 已完成工单，按实际完成耗时判断是否达标
    if work_order.status == '5':
        record = work_order.workorderrecord_set.filter(record_type='3').order_by('add_time').last()
        if record and record.add_time:
            elapsed_seconds = (record.add_time - start_time).total_seconds()
        else:
            elapsed_seconds = (now - start_time).total_seconds()

        if elapsed_seconds <= 0:
            return {'level': 'achieved', 'label': '已达标'}

        if elapsed_seconds <= total_seconds:
            return {'level': 'achieved', 'label': '已达标'}

        return {'level': 'overtime', 'label': '超时完成'}

    # 未完成工单，按当前进度判断预警/超时
    if now > deadline:
        return {'level': 'overtime', 'label': '已超时'}

    elapsed_seconds = (now - start_time).total_seconds()
    ratio = elapsed_seconds / total_seconds if total_seconds > 0 else 0

    if ratio >= rule.warning_ratio:
        return {'level': 'warning', 'label': '预警'}

    return {'level': 'normal', 'label': '正常'}


class WorkOrderView(LoginRequiredMixin, View):
    """
    工单视图：根据前端请求的URL 分为个视图：我创建的工单、我审批的工单和我收到的工单
    """

    def get(self, request):
        ret = Menu.getMenuByRequestUrl(url=request.path_info)
        status_list = []
        filters = dict()
        for work_order_status in WorkOrder.status_choices:
            status_dict = dict(item=work_order_status[0], value=work_order_status[1])
            status_list.append(status_dict)
        if request.user.department_id == 9:  # 销售部门只能看自己的设备信息
            filters['belongs_to_id'] = request.user.id
        customers = Customer.objects.filter(**filters).order_by('unit')
        ret['status_list'] = status_list
        ret['customers'] = customers
        return render(request, 'personal/workorder/workorder.html', ret)


class WorkOrderListView(LoginRequiredMixin, View):
    """
    工单列表：通过前端传递回来的url来区分不同视图，返回相应列表数据
    """
    def get(self, request):
        filters = dict()
        sla_level_filter = ''
        if 'main_url' in request.GET and request.GET['main_url'] == '/personal/workorder_Icrt/':
            filters['proposer_id'] = request.user.id
        if 'main_url' in request.GET and request.GET['main_url'] == '/personal/workorder_app/':
            filters['approver_id'] = request.user.id
            filters['status__in'] = ['0', '1', '2', '3', '4', '5']  # [FIX] Allow approver to see status '1' (saved)
        if 'main_url' in request.GET and request.GET['main_url'] == '/personal/workorder_rec/':
            filters['receiver_id'] = request.user.id
        if 'number' in request.GET and request.GET['number']:
            filters['number__icontains'] = request.GET['number']
        if 'workorder_status' in request.GET and request.GET['workorder_status']:
            filters['status'] = request.GET['workorder_status']
        if 'customer' in request.GET and request.GET['customer']:
            filters['customer_id'] = request.GET['customer']
        if 'sla_level' in request.GET and request.GET['sla_level']:
            sla_level_filter = request.GET['sla_level']

        data = []
        for work_order in WorkOrder.objects.filter(**filters).order_by('-add_time'):
            sla = get_workorder_sla_status(work_order)
            if sla_level_filter and sla.get('level') != sla_level_filter:
                continue
            item = {
                'id': work_order.id,
                'number': work_order.number,
                'title': work_order.title,
                'type': work_order.type,
                'status': work_order.status,
                'do_time': work_order.do_time,
                'customer__unit': work_order.customer.unit if work_order.customer else '',
                'proposer__name': work_order.proposer.name if work_order.proposer else '',
                'sla_level': sla.get('level', 'none'),
                'sla_label': sla.get('label', ''),
            }
            data.append(item)

        ret = dict(data=data)

        return HttpResponse(json.dumps(ret, cls=DjangoJSONEncoder), content_type='application/json')


class WorkOrderCreateView(LoginRequiredMixin, View):

    def get(self, request):
        type_list = []
        filters = dict()
        for work_order_type in WorkOrder.type_choices:
            type_dict = dict(item=work_order_type[0], value=work_order_type[1])
            type_list.append(type_dict)
        if request.user.department_id == 9:  # 新建工单时销售部门只能选择自己的用户信息
            filters['belongs_to_id'] = request.user.id
        customer = Customer.objects.values().filter(**filters)
        role = get_object_or_404(Role, title='审批')
        # [FIX] Force add current user to approver list
        approver = list(role.userprofile_set.all())
        if request.user.id not in [u.id for u in approver]:
            approver.append(request.user)
        try:
            number = WorkOrder.objects.latest('number').number
        except WorkOrder.DoesNotExist:
            number = ""
        new_number = ToolKit.bulidNumber('SX', 9, number)
        ret = {
            'type_list': type_list,
            'customer': customer,
            'approver': approver,
            'new_number': new_number
        }
        return render(request, 'personal/workorder/workorder_create.html', ret)

    def post(self, request):
        res = dict()
        work_order = WorkOrder()
        work_order_form = WorkOrderCreateForm(request.POST, instance=work_order)
        if work_order_form.is_valid():
            work_order_form.save()
            res['status'] = 'success'
            if work_order.status == "2":
                res['status'] = 'submit'
                try:
                    SendMessage.send_workorder_email(request.POST['number'])
                    res['status'] = 'submit_send'
                except Exception:
                    pass
        else:
            pattern = '<li>.*?<ul class=.*?><li>(.*?)</li>'
            errors = str(work_order_form.errors)
            work_order_form_errors = re.findall(pattern, errors)
            res = {
                'status': 'fail',
                'work_order_form_errors': work_order_form_errors[0]
            }
        return HttpResponse(json.dumps(res), content_type='application/json')


class WorkOrderDetailView(LoginRequiredMixin, View):

    def get(self, request):
        ret = dict()
        admin_user_list = []
        if 'id' in request.GET and request.GET['id']:
            work_order = get_object_or_404(WorkOrder, pk=request.GET['id'])
            work_order_record = work_order.workorderrecord_set.all().order_by('add_time')
            try:
                role = Role.objects.get(title="管理")
                admin_user_ids = role.userprofile_set.values('id')
                for admin_user_id in admin_user_ids:
                    admin_user_list.append(admin_user_id['id'])
            except Exception:
                pass
            user_list = [work_order.proposer_id, work_order.approver_id, work_order.receiver_id]
            user_list.extend(admin_user_list)

            # 和工单无关联的用户禁止通过手动指定ID的形式非法获取数据
            if request.user.id in user_list:
                ret['work_order'] = work_order
                ret['work_order_record'] = work_order_record
            else:
                ret['ban'] = 'ban'
        return render(request, 'personal/workorder/workorder_detail.html', ret)


class WorkOrderDeleteView(LoginRequiredMixin, View):

    def post(self, request):
        ret = dict(result=False)
        if 'id' in request.POST and request.POST['id']:
            status = get_object_or_404(WorkOrder, pk=request.POST['id']).status
            if int(status) <= 1:
                id_list = map(int, request.POST.get('id').split(','))
                WorkOrder.objects.filter(id__in=id_list).delete()
                ret['result'] = True
        return HttpResponse(json.dumps(ret), content_type='application/json')


class WorkOrderUpdateView(LoginRequiredMixin, View):

    def get(self, request):
        type_list = []
        filters = dict()
        if 'id' in request.GET and request.GET['id']:
            work_order = get_object_or_404(WorkOrder, pk=request.GET['id'])
        for work_order_type in WorkOrder.type_choices:
            type_dict = dict(item=work_order_type[0], value=work_order_type[1])
            type_list.append(type_dict)
        if request.user.department_id == 9:
            filters['belongs_to_id'] = request.user.id
        customer = Customer.objects.values().filter(**filters)
        role = get_object_or_404(Role, title='审批')
        # [FIX] Force add current user to approver list
        approver = list(role.userprofile_set.all())
        if request.user.id not in [u.id for u in approver]:
            approver.append(request.user)
        ret = {
            'work_order': work_order,
            'type_list': type_list,
            'customer': customer,
            'approver': approver,
        }
        return render(request, 'personal/workorder/workorder_update.html', ret)

    def post(self, request):
        res = dict()
        work_order = get_object_or_404(WorkOrder, pk=request.POST['id'])
        work_order_form = WorkOrderUpdateForm(request.POST, instance=work_order)
        if int(work_order.status) <= 1:
            if work_order_form.is_valid():
                work_order_form.save()
                res['status'] = 'success'
                if work_order.status == "2":
                    res['status'] = 'submit'
                    try:
                        SendMessage.send_workorder_email(request.POST['number'])
                        res['status'] = 'submit_send'
                    except Exception:
                        pass
            else:
                pattern = '<li>.*?<ul class=.*?><li>(.*?)</li>'
                errors = str(work_order_form.errors)
                work_order_form_errors = re.findall(pattern, errors)
                res = {
                    'status': 'fail',
                    'work_order_form_errors': work_order_form_errors[0]
                }
        else:
            res['status'] = 'ban'
        return HttpResponse(json.dumps(res), content_type='application/json')


class WrokOrderSendView(LoginRequiredMixin, View):
    """
    工单派发： 由审批人完成工单派发，记录派发状态 '1'，
    """

    def get(self, request):
        ret = dict()
        # [FIX] Force add current user to engineers list
        engineers = list(User.objects.filter(department__title='技术部'))
        if request.user.id not in [u.id for u in engineers]:
            engineers.append(request.user)
        work_order = get_object_or_404(WorkOrder, pk=request.GET['id'])
        ret['engineers'] = engineers
        ret['work_order'] = work_order
        ret['record_type'] = "1"
        return render(request, 'personal/workorder/workorder_send.html', ret)

    def post(self, request):
        res = dict(status='fail')
        work_order_record_form = WorkOrderRecordForm(request.POST)
        if work_order_record_form.is_valid():
            work_order = get_object_or_404(WorkOrder, pk=request.POST['work_order'])
            status = work_order.status
            # [FIX] Allow status '1' (Saved) to be dispatched as well, assuming it acts as an implicit submit
            if status in ['0', '1', '2'] and request.user.id == work_order.approver_id:
                work_order_record_form.save()
                work_order.receiver_id = request.POST['receiver']
                work_order.status = "3"
                work_order.do_time = request.POST['do_time']
                work_order.save()
                res['status'] = 'success'
                try:
                    SendMessage.send_workorder_email(request.POST['number'])
                    res['status'] = 'success_send'
                except Exception:
                    pass

            else:
                res['status'] = 'ban'
        return HttpResponse(json.dumps(res, cls=DjangoJSONEncoder), content_type='application/json')



class WorkOrderExecuteView(LoginRequiredMixin, View):

    def get(self, request):
        ret = dict()
        work_order = get_object_or_404(WorkOrder, pk=request.GET['id'])
        ret['work_order'] = work_order
        ret['record_type'] = "2"
        return render(request, 'personal/workorder/workorder_execute.html', ret)

    def post(self, request):
        res = dict(status='fail')
        work_order_record_form = WorkOrderRecordForm(request.POST)
        work_order = get_object_or_404(WorkOrder, pk=request.POST['work_order'])
        if work_order_record_form.is_valid() and work_order.receiver_id == request.user.id:
            status = work_order.status
            if status == '3' and request.user.id == work_order.receiver_id:
                work_order_record_form.save()
                work_order.status = "4"
                work_order.save()
                res['status'] = 'success'
                try:
                    SendMessage.send_workorder_email(request.POST['number'])
                    res['status'] = 'success_send'
                except Exception as e:
                    pass
            else:
                res['status'] = 'ban'
        return HttpResponse(json.dumps(res, cls=DjangoJSONEncoder), content_type='application/json')


class WorkOrderFinishView(LoginRequiredMixin, View):

    def get(self, request):
        ret = dict()
        work_order = get_object_or_404(WorkOrder, pk=request.GET['id'])
        ret['work_order'] = work_order
        ret['record_type'] = "3"
        return render(request, 'personal/workorder/workorder_finish.html', ret)

    def post(self, request):
        res = dict(status='fail')
        work_order_record_form = WorkOrderRecordForm(request.POST)
        work_order = get_object_or_404(WorkOrder, pk=request.POST['work_order'])
        if work_order_record_form.is_valid() and work_order.proposer.id == request.user.id:
            status = work_order.status
            if status == '4' and request.user.id == work_order.proposer_id:
                work_order_record_form.save()
                work_order.status = "5"
                work_order.save()
                res['status'] = 'success'
                try:
                    SendMessage.send_workorder_email(request.POST['number'])
                    res['status'] = 'success_send'
                except Exception as e:
                    pass
            else:
                res['status'] = 'ban'
        return HttpResponse(json.dumps(res, cls=DjangoJSONEncoder), content_type='application/json')


class WorkOrderReturnView(LoginRequiredMixin, View):

    def get(self, request):
        ret = dict()
        work_order = get_object_or_404(WorkOrder, pk=request.GET['id'])
        ret['work_order'] = work_order
        ret['record_type'] = "0"
        return render(request, 'personal/workorder/workorder_return.html', ret)

    def post(self, request):
        res = dict(status='fail')
        work_order_record_form = WorkOrderRecordForm(request.POST)
        work_order = get_object_or_404(WorkOrder, pk=request.POST['work_order'])
        if work_order_record_form.is_valid():
            status = work_order.status
            if status == '3':
                work_order_record_form.save()
                work_order.status = "0"
                work_order.save()
                res['status'] = 'success'
                try:
                    SendMessage.send_workorder_email(request.POST['number'])
                    res['status'] = 'success_send'
                except Exception as e:
                    pass
                work_order.receiver = None
                work_order.save()
            else:
                res['status'] = 'ban'
        return HttpResponse(json.dumps(res, cls=DjangoJSONEncoder), content_type='application/json')

class WorkOrderUploadView(LoginRequiredMixin, View):
    """
    上传配置资料：工单执行记录配置资料上传
    """
    def get(self, request):
        ret = dict()
        work_order = get_object_or_404(WorkOrder, pk=request.GET['id'])
        ret['work_order'] = work_order
        return render(request, 'personal/workorder/workorder_upload.html', ret)

    def post(self, request):
        res = dict(status='fail')
        #work_order_record = get_object_or_404(WorkOrderRecord, name_id=request.user.id, work_order_id=request.POST['id'])
        filters = dict(name_id=request.user.id, work_order_id=request.POST['id'])
        work_order_record = WorkOrderRecord.objects.filter(**filters).last()
        work_order_record_upload_form = WorkOrderRecordUploadForm(request.POST, request.FILES, instance=work_order_record)
        if work_order_record_upload_form.is_valid():
            work_order_record_upload_form.save()
            res['status'] = 'success'
        return HttpResponse(json.dumps(res, cls=DjangoJSONEncoder), content_type='application/json')


class WorkOrderProjectUploadView(LoginRequiredMixin, View):
    """
    上传项目资料：工单内容项目资料上传
    """
    def get(self, request):
        ret = dict()
        work_order = get_object_or_404(WorkOrder, pk=request.GET['id'])
        ret['work_order'] = work_order
        return render(request, 'personal/workorder/workorder_project_upload.html', ret)

    def post(self, request):
        res = dict(status='fail')
        work_order = get_object_or_404(WorkOrder, pk=request.POST['id'])
        work_order_project_upload_form = WorkOrderProjectUploadForm(request.POST, request.FILES, instance=work_order)
        if work_order_project_upload_form.is_valid() and request.user.id == work_order.proposer_id:
            work_order_project_upload_form.save()
            res['status'] = 'success'
        return HttpResponse(json.dumps(res, cls=DjangoJSONEncoder), content_type='application/json')


class WorkOrderDocumentView(LoginRequiredMixin, View):
    """
    工单文档
    """

    def get(self, request):
        ret = Menu.getMenuByRequestUrl(url=request.path_info)

        return render(request, 'personal/workorder/document.html', ret)


class WorkOrderDocumentListView(LoginRequiredMixin, View):
    """
    工单文档列表
    """
    def get(self, request):
        fields = ['work_order__number', 'work_order__customer__unit', 'name__name', 'add_time', 'file_content']
        ret = dict(data=list(WorkOrderRecord.objects.filter(~Q(file_content='')).values(*fields).order_by('-add_time')))

        return HttpResponse(json.dumps(ret, cls=DjangoJSONEncoder), content_type='application/json')


class SlaDashboardView(LoginRequiredMixin, View):

    def get(self, request):
        ret = Menu.getMenuByRequestUrl(url=request.path_info)

        return render(request, 'personal/workorder/sla_dashboard.html', ret)


class SlaStatisticsApiView(LoginRequiredMixin, View):

    def get(self, request):
        year = timezone.now().year
        if 'year' in request.GET and request.GET['year']:
            try:
                year = int(request.GET['year'])
            except ValueError:
                pass

        months = range(1, 13)
        month_labels = [u"%d月" % m for m in months]
        total_list = []
        in_sla_list = []
        overtime_list = []
        rate_list = []

        for month in months:
            start_date = date(year=year, month=month, day=1)
            if month == 12:
                end_date = date(year=year + 1, month=1, day=1)
            else:
                end_date = date(year=year, month=month + 1, day=1)

            orders = WorkOrder.objects.filter(add_time__gte=start_date, add_time__lt=end_date)
            total = orders.count()
            in_sla = 0
            overtime = 0

            for work_order in orders:
                sla = get_workorder_sla_status(work_order)
                level = sla.get('level')
                if level == 'achieved':
                    in_sla += 1
                elif level == 'overtime':
                    overtime += 1

            if total > 0:
                rate = round(float(in_sla) * 100.0 / float(total), 2)
            else:
                rate = 0

            total_list.append(total)
            in_sla_list.append(in_sla)
            overtime_list.append(overtime)
            rate_list.append(rate)

        # 年度维度：按工单类型和客户统计 SLA 情况
        type_map = dict(WorkOrder.type_choices)
        type_stats = {}
        customer_stats = {}

        year_start = date(year=year, month=1, day=1)
        year_end = date(year=year + 1, month=1, day=1)
        year_orders = WorkOrder.objects.filter(add_time__gte=year_start, add_time__lt=year_end)

        for work_order in year_orders:
            sla = get_workorder_sla_status(work_order)
            level = sla.get('level')

            # 按工单类型统计
            work_type = work_order.type
            if work_type not in type_stats:
                type_stats[work_type] = {'total': 0, 'in_sla': 0, 'overtime': 0}
            type_stats[work_type]['total'] += 1
            if level == 'achieved':
                type_stats[work_type]['in_sla'] += 1
            elif level == 'overtime':
                type_stats[work_type]['overtime'] += 1

            # 按客户统计
            customer_name = work_order.customer.unit if work_order.customer else u'未设置客户'
            if customer_name not in customer_stats:
                customer_stats[customer_name] = {'total': 0, 'in_sla': 0, 'overtime': 0}
            customer_stats[customer_name]['total'] += 1
            if level == 'achieved':
                customer_stats[customer_name]['in_sla'] += 1
            elif level == 'overtime':
                customer_stats[customer_name]['overtime'] += 1

        type_result = []
        for work_type, stats in type_stats.items():
            total_t = stats['total']
            in_sla_t = stats['in_sla']
            overtime_t = stats['overtime']
            rate_t = round(float(in_sla_t) * 100.0 / float(total_t), 2) if total_t > 0 else 0
            type_result.append({
                'code': work_type,
                'name': type_map.get(work_type, work_type),
                'total': total_t,
                'in_sla': in_sla_t,
                'overtime': overtime_t,
                'rate': rate_t,
            })

        customer_items = []
        for name, stats in customer_stats.items():
            total_c = stats['total']
            in_sla_c = stats['in_sla']
            overtime_c = stats['overtime']
            rate_c = round(float(in_sla_c) * 100.0 / float(total_c), 2) if total_c > 0 else 0
            customer_items.append({
                'name': name,
                'total': total_c,
                'in_sla': in_sla_c,
                'overtime': overtime_c,
                'rate': rate_c,
            })

        # 按工单总数倒序取前 10 个客户
        customer_items.sort(key=lambda x: x['total'], reverse=True)
        customer_result = customer_items[:10]

        data = {
            'year': year,
            'months': month_labels,
            'total': total_list,
            'in_sla': in_sla_list,
            'overtime': overtime_list,
            'rate': rate_list,
            'type_stats': type_result,
            'customer_stats': customer_result,
            'customer_stats': customer_result,
        }

        return HttpResponse(json.dumps(data, cls=DjangoJSONEncoder), content_type='application/json')
