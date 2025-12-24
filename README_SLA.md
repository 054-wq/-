# SLA 预警与统计功能设计说明

## 一、现有工单模块概况

- **模型**（`apps/personal/models.py`）
  - `WorkOrder`：工单主表
    - 关键字段：`type`、`status`、`do_time`（安排时间）、`add_time`（创建时间）、`customer`、`proposer`、`approver`、`receiver`。
    - 状态枚举：
      - `0`：工单已退回
      - `1`：新建-保存
      - `2`：提交-等待审批
      - `3`：已审批-等待执行
      - `4`：已执行-等待确认
      - `5`：工单已完成
  - `WorkOrderRecord`：工单执行/流转记录
    - 关键字段：`record_type`（0 退回 / 1 派发 / 2 执行 / 3 确认）、`content`、`file_content`、`add_time`。

- **视图**（`apps/personal/views_work_order.py`）
  - `WorkOrderView`：工单页面入口（列表页模板）。
  - `WorkOrderListView`：工单列表数据接口（DataTables Ajax）。
  - `WrokOrderSendView` / `WorkOrderExecuteView` / `WorkOrderFinishView` / `WorkOrderReturnView` 等：工单流转处理。

- **统计与通知**
  - `apps/personal/views.PersonalView` + `apps/utils/toolkit.py` 已有按月/年工单数量统计函数：
    - `get_month_work_order_count`
    - `get_year_work_order_count`
  - `apps/utils/toolkit.SendMessage.send_workorder_email` 已实现工单状态变更的邮件通知（提交、派发、执行、确认、退回）。

- **前端**
  - `templates/personal/workorder/workorder.html`：
    - 使用 DataTables 展示工单列表。
    - 列字段：工单号 / 标题 / 客户单位 / 工单类型 / 工单状态 / 安排时间 / 申请人 / 操作。

在此基础上，可以叠加 “SLA 预警与统计” 功能，而不破坏原有流程。

---

## 二、SLA 预警与统计总体目标

在现有工单模块基础上，实现：

1. **SLA 规则配置**：支持按工单类型 / 客户配置不同的 SLA 目标（响应时间、解决时间等）。
2. **预警机制**：在工单接近或超过 SLA 目标时，给出“预警/超时”状态提示。
3. **通知渠道**：至少支持页面内高亮和标签展示，必要时可扩展邮件通知。
4. **统计报表与趋势分析**：提供按月/年维度的 SLA 达标率、超时工单数量、类型与客户分布等统计。

设计原则：

- 尽量 **不改动现有字段**，通过新增模型与运行时计算来扩展功能。
- 优先保证 **页面上的可见预警**，邮件等外部集成可按需启用。
- 统计逻辑与现有 `ToolKit` 中的统计方式保持风格一致，便于维护。

---

## 三、SLA 规则配置设计

### 1. 新增数据模型（示例）

在 `apps/personal/models.py` 中新增 `WorkOrderSlaRule`：

```python
class WorkOrderSlaRule(models.Model):
    name = models.CharField(max_length=50, verbose_name='SLA 规则名称')
    work_order_type = models.CharField(
        max_length=10,
        choices=WorkOrder.type_choices,
        blank=True,
        null=True,
        verbose_name='工单类型'
    )
    customer = models.ForeignKey(
        Customer,
        blank=True,
        null=True,
        verbose_name='客户',
        on_delete=models.SET_NULL,
    )
    response_limit_hours = models.PositiveIntegerField(default=0, verbose_name='响应时长上限(小时)')
    resolve_limit_hours = models.PositiveIntegerField(default=0, verbose_name='解决时长上限(小时)')
    warning_ratio = models.FloatField(default=0.8, verbose_name='预警阈值(0-1)')
    notify_email = models.BooleanField(default=False, verbose_name='是否邮件通知')
    notify_site = models.BooleanField(default=True, verbose_name='是否站内高亮')
    is_active = models.BooleanField(default=True, verbose_name='是否启用')

    class Meta:
        verbose_name = '工单 SLA 规则'
        verbose_name_plural = verbose_name

    def __str__(self):
        return self.name
```

### 2. 规则匹配策略

针对每个工单 `WorkOrder`，按如下优先级寻找匹配的 SLA 规则：

1. **客户 + 类型 完全匹配**：`customer` 与 `work_order_type` 都匹配。
2. **仅类型匹配**：`work_order_type` 匹配，`customer` 为空。
3. **仅客户匹配**：`customer` 匹配，`work_order_type` 为空。
4. **全局规则**：`customer` 为空、`work_order_type` 为空，作为默认 SLA。

找不到规则时，可以认为该工单不参与 SLA 计算（或使用默认无限制）。

---

## 四、SLA 指标与预警逻辑

### 1. 指标定义

支持两个核心 SLA 指标：

1. **响应时间 SLA**（可选）：
   - 起点：`WorkOrder.add_time`（工单创建时间）。
   - 终点：第一条 `WorkOrderRecord`，`record_type='1'`（派发记录）的 `add_time`。
   - 目标：在 `response_limit_hours` 内完成派发。

2. **解决时间 SLA**：
   - 起点：`WorkOrder.add_time`。
   - 终点：第一条 `WorkOrderRecord`，`record_type='3'`（确认记录）的 `add_time`。
   - 目标：在 `resolve_limit_hours` 内完成整个工单闭环。

### 2. 运行时计算

给定 `WorkOrder` 实例和匹配到的 `WorkOrderSlaRule`：

1. 计算目标时间：
   - `response_deadline = add_time + response_limit_hours`（如 >0）。
   - `resolve_deadline = add_time + resolve_limit_hours`（如 >0）。

2. 当前进度（以解决时间 SLA 为例）：
   - 若 `resolve_limit_hours > 0`：
     - `elapsed = now - add_time`
     - `total = resolve_deadline - add_time`
     - `ratio = elapsed / total`

3. 基于 `ratio` 和当前工单状态确定 SLA 状态：
   - `正常`：`ratio < warning_ratio` 且当前时间未超过 deadline。
   - `预警`：`warning_ratio <= ratio < 1` 且未超过 deadline。
   - `超时`：当前时间 > deadline，且工单状态未完成（如 status != '5'）。
   - `已达标`：工单已完成（`status='5'`），且实际耗时 <= 目标时长。

4. 响应时间 SLA 类似，只是终点为 `record_type='1'` 的记录时间。

### 3. 集成位置（后端）

- 在 `apps/personal/views_work_order.py` 中新增一个内部工具函数，例如：
  - `get_workorder_sla_status(work_order)`：返回一个字典：
    - `{'status': 'normal|warning|overtime|achieved|none', 'text': '正常/预警/超时/已达标', 'color': 'green|orange|red|gray'}`。
- 在 `WorkOrderListView` 里，不再只用 `values()`，而是遍历 `WorkOrder` 实例，构造数据时增加 `sla_status` 字段。

---

## 五、通知渠道设计

### 1. 站内可视化预警

在 `templates/personal/workorder/workorder.html` 的 DataTables 列定义中：

- 新增一列：`SLA 状态`。
- 渲染逻辑示例（基于后端提供的 `row.sla_status`）：
  - `正常`：绿色小按钮，如 `btn-success`。
  - `预警`：橙色小按钮，如 `btn-warning`。
  - `超时`：红色小按钮，如 `btn-danger`。
  - `已达标`：灰色或默认按钮，如 `btn-default`。

可以进一步：

- 对预警/超时的行添加背景色（使用额外的 CSS class）。
- 在搜索条件中增加一个可选筛选项：按 SLA 状态筛选工单。

### 2. 邮件通知（可选）

在 `apps/utils/toolkit.py` 中，利用已有的 `SendMessage` 体系扩展：

- 新增方法示意：

```python
class SendMessage(object):
    @classmethod
    def send_sla_warning_email(cls, work_order, level):
        # level: 'warning' 或 'overtime'
        # 组装标题与内容，通知相关责任人（如 approver / receiver / proposer）
        pass
```

- 触发时机示例：
  - 在打开工单详情或定期任务中检测到：
    - 工单从 `正常` -> `预警` 或 `预警` -> `超时` 状态时，且匹配的 `WorkOrderSlaRule.notify_email=True`。

为了避免重复邮件，需要在某处记录已经发送过的预警（可以后续通过新增字段/日志记录实现，这里只做设计预留）。

---

## 六、统计报表与趋势分析设计

### 1. 新增视图与接口

在 `apps/personal/views_work_order.py` 或 `apps/personal/views.py` 中新增两个视图：

1. `SlaDashboardView`：
   - 负责渲染 SLA 统计页面模板（如 `personal/workorder/sla_dashboard.html`）。
   - 页面中通过 Ajax 请求获取统计数据。

2. `SlaStatisticsApiView`：
   - 返回 JSON 统计数据，供前端图表使用。

### 2. 统计内容示例

按时间维度（年/月）统计：

- 总工单数。
- SLA 内完成的工单数。
- 超时工单数。
- SLA 达标率 = `达标数 / 总数`。

并支持以下维度细分：

- 按工单类型划分（初次安装/售后现场/远程支持/售前支持）。
- 按客户划分（Top N 客户的 SLA 表现）。

### 3. 工具函数示意

在 `apps/utils/toolkit.py` 中新增类似于现有 `get_month_work_order_count` 的函数，例如：

```python
def get_month_sla_statistics(year=None):
    """返回指定年份 1~12 月的 SLA 统计数据"""
    # 伪代码示意：
    # for month in 1..12:
    #   计算该月所有工单数量 total
    #   其中在 SLA 内完成的数量 in_sla
    #   超时数量 overtime
    #   计算达标率
    #   组织为 [{"month": 1, "total": ..., "in_sla": ..., "overtime": ..., "rate": ...}, ...]
    pass
```

前端可以使用 ECharts（项目中已有）来生成柱状图/折线图展示这些数据。参考 README 原有的统计图效果即可。

---

## 七、与现有系统的集成方式

### 1. 后端集成点

- `apps/personal/models.py`
  - 新增 `WorkOrderSlaRule` 模型（不改现有模型字段）。

- `apps/utils/toolkit.py`
  - 新增 SLA 统计函数（如 `get_month_sla_statistics`）。
  - 预留/实现 `send_sla_warning_email`（可选）。

- `apps/personal/views_work_order.py`
  - 增加计算 SLA 状态的内部函数（如 `get_workorder_sla_status`）。
  - `WorkOrderListView` 在返回 JSON 数据时增加 `sla_status` 字段。
  - 新增 SLA 统计视图：`SlaDashboardView` 与 `SlaStatisticsApiView`。

- `gistandard/urls.py`
  - 新增 URL：
    - `/personal/workorder_sla/` (SLA Dashboard 页面)。
    - `/personal/workorder_sla/statistics` (SLA 统计数据接口)。

### 2. 前端集成点

- `templates/personal/workorder/workorder.html`
  - DataTables 增加一列 "SLA 状态"。
  - 根据 `sla_status` 字段，在 JS 渲染中使用不同按钮样式/颜色。

- 新增 `templates/personal/workorder/sla_dashboard.html`
  - 展示 SLA 统计与趋势图表。
  - 通过 Ajax 请求 `SlaStatisticsApiView` 获取统计 JSON 数据。

---

## 八、后续可扩展方向

1. **更细粒度的 SLA 规则**
   - 按工单优先级、产品线等维度增加规则条件。

2. **多级通知**
   - 不同严重级别（预警/超时）发送给不同角色（执行人 / 部门负责人 / 管理员）。

3. **SLA 违规记录与考核**
   - 为每个超时工单生成一条 "SLA 违规记录"，可按个人 / 部门统计考核指标。

4. **配置化界面**
   - 提供基于 xadmin 或自定义配置页面，让运维/管理员通过前端界面维护 `WorkOrderSlaRule`，无需直接操作数据库。

---

本文件仅为 “SLA 预警与统计” 功能的设计说明文档，用于后续在此基础上逐步实现具体代码（模型迁移、视图与模板修改等）。
