import xadmin

from .models import WorkOrderSlaRule


class WorkOrderSlaRuleAdmin(object):
    list_display = ['id', 'name', 'work_order_type', 'customer', 'response_limit_hours', 'resolve_limit_hours',
                    'warning_ratio', 'notify_email', 'notify_site', 'is_active']
    list_filter = ['work_order_type', 'customer', 'is_active']
    list_editable = ['response_limit_hours', 'resolve_limit_hours', 'warning_ratio', 'notify_email', 'notify_site',
                     'is_active']


xadmin.site.register(WorkOrderSlaRule, WorkOrderSlaRuleAdmin)
