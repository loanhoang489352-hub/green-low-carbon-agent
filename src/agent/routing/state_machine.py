"""确定性路由规则链:取消/续接/继续/多任务/天气/知识/假设/填槽。

这里按**原始顺序**跑所有「不需要 LLM」的确定性规则(有状态过渡 + 无状态关键词前置)。
顺序不能随意重排:无状态关键词前置(天气/知识/假设)必须夹在「继续」和「填槽」之间,
否则「北京天气如何」带 hints 时会被填槽的 hints 兜底误判成 update。

每个 transition_* 返回 Optional[Demand],None 表示不适用,继续下一条。
"""
import re
from typing import Optional

from .demand import Demand
from .task_context import task_message
from .patterns import (
    DAILY_ACTION, ENERGY, TRAVEL, EXPLAIN, NEGATIVE_PLAN, PLAN, domain_of,
    is_daily_action_request, is_green_knowledge_query, planning_intent,
)


def is_energy_confirmation(text):
    """Only affirmative controls. Questions, quotations and negative mentions are not consent."""
    return bool(re.fullmatch(
        r'\s*(?:好[的啊]?[,， ]*)?(?:请|帮我|我想|我要|我)?'
        r'(?:(?:确认|采纳|同意)(?:此|这个|该|这份|当前)?(?:家庭节能|节能)?(?:方案|计划|草案)'
        r'|就按这个(?:来|做|方案)|开始执行(?:此|这个|该)?方案'
        r'|(?:确认资料|资料已确认|够了)[,， ]*(?:请)?(?:出方案|生成报告)'
        r'|(?:(?:确认|采纳)(?:此|这个|该|这份)?(?:家庭节能|节能)?(?:方案|计划|草案)?[,， ]*(?:并|后)?|确认资料|资料已确认|够了)?'
        r'(?:请|帮我)?(?:生成|给我|出)(?:一份)?(?:完整的?)?(?:家庭节能|节能)?(?:html)?报告)[吧。！!\s]*',
        str(text or ''), re.I))


def is_route_confirmation(text):
    return bool(re.fullmatch(
        r'\s*(?:我|请|好的?[,， ]*)?(?:确认(?:按|选|采用|选择|用)?|就选|选择|选|按|就按|走)'
        r'(?:此|这条|这个|当前|推荐的?)?(?:地铁|公交|骑行|共享单车|单车|步行|自驾|高铁|动车|推荐)?'
        r'(?:路线|方案)?(?:出发)?[吧。！!\s]*', str(text or ''))
        and re.search(r'地铁|公交|骑行|单车|步行|自驾|高铁|动车|推荐|路线|方案|出发', str(text or '')))


class DialogStateMachine:
    """确定性路由规则链(继续/取消/填槽 + 关键词前置)。

    handle() 按固定顺序尝试各规则;命中即返回 Demand,否则返回 None(交给路由器继续)。
    recurse: 回调,用于续接 pending 任务时重新解释原任务消息(通常是路由器的 understand)。
    """

    def handle(self, text, state=None, hints=None, profile=None, recurse=None) -> Optional[Demand]:
        state = state or {}
        for fn in (self._cancel, self._conversation_reference, self._resume_task, self._resume_pending,
                   self._intake_opt_in,
                   self._split_multi_request, self._weather_explain, self._green_knowledge, self._explain_negative,
                   self._hypothetical, self._daily_action, self._clarification_answer, self._travel_intake_answer,
                   self._itinerary_request, self._explicit_plan,
                   self._energy_intake_answer, self._fill_slot):
            demand = fn(text, state, hints, profile, recurse)
            if demand is not None:
                if not demand.rule:
                    demand.rule = fn.__name__.lstrip('_')
                return demand
        return None

    def control(self, text, state):
        """Interpret unambiguous controls before an intake can consume their text as data."""
        if (state.get("active_domain") == "travel" and state.get("travel_route_pending")
                and is_route_confirmation(text)):
            return Demand(domain='travel', act='update', intent='travel_planning', relation='continue',
                          message=text, evidence=text[:300], rule='natural_route_confirm')
        for fn in (self._cancel, self._resume_task, self._conversation_reference, self._draft_response):
            demand = fn(text, state, None, None, None)
            if demand is not None:
                demand.rule = fn.__name__.lstrip('_')
                return demand
        return None

    # ---- 各规则(原始顺序) ----

    def _cancel(self, text, state, hints, profile, recurse):
        specific = re.fullmatch(r'\s*(?:取消(?:这次|本次)?|不做)(家庭节能|节能|旅行|行程|出行|低碳出行)(?:方案|任务|计划)?[了吧。！!\s]*', text)
        if specific:
            return Demand(domain='energy' if '节能' in specific[1] else 'travel', act='cancel',
                          intent='feedback', relation='cancel', evidence=text[:300], message=text)
        if re.fullmatch(r'\s*(取消|算了|不做了|停止|取消当前任务)[吧。！!\s]*', text):
            return Demand(domain=state.get('active_domain', '') or domain_of(text),
                          act='cancel', intent='feedback', relation='cancel',
                          evidence=text[:300], message=text)
        return None

    def _conversation_reference(self, text, state, hints, profile, recurse):
        # 记忆请求与历史追问交给带完整近期消息的回答分支。话题词(如“节能建议”)
        # 不能把“我刚才的预算是多少”变成启动一项新的家庭规划任务。
        instruction = re.search(r'请?记住|记一下|不要忘记|别忘记', text)
        reference = re.search(r'刚才|之前|上次|前面|前几轮|半年前|上个月|上周|你还记得|我说过|我提过', text)
        inquiry = re.search(r'多少|什么|是否|吗|怎样|如何|哪|回顾|总结|重复', text)
        if instruction or (reference and inquiry):
            active = state.get('active_domain', '')
            return Demand(domain='general', act='advise', intent='advice_request',
                          relation='interrupt' if active else ('continue' if state.get('recent') else 'new'),
                          evidence=text[:300], message=text)
        return None

    def _resume_pending(self, text, state, hints, profile, recurse):
        pending = state.get('pending_tasks') or []
        if pending and re.fullmatch(r'(?:先|继续|处理|看看|做)?(?:家庭节能|节能|出行|低碳出行|继续|下一个)[吧。\s]*', text):
            wanted = 'energy' if '节能' in text else 'travel' if '出行' in text else pending[0]['domain']
            task = next((p for p in pending if p['domain'] == wanted), None)
            if task:
                if not (re.search(ENERGY, task['message']) and re.search(TRAVEL, task['message'])):
                    if recurse is None:
                        return None
                    selected = recurse(task['message'], {}, profile, hints={})
                    selected.relation = 'resume'
                    selected.domain = wanted
                    return selected
                return Demand(domain=wanted, act='plan', intent=planning_intent(wanted),
                              relation='resume', message=task['message'], evidence=text[:300])
        return None

    def _resume_task(self, text, state, hints, profile, recurse):
        from .task_stack import top_resumable_frame
        control = re.fullmatch(
            r'\s*(?:请|帮我|我们)?(?:继续|接着|恢复|回到|返回)(?:做|处理|说|刚才|之前|上次|原来)?'
            r'(?:的)?(?P<domain>家庭节能|节能|低碳出行|出行|旅行|行程|路线)?'
            r'(?:方案|计划|任务|规划|草案|那个任务|刚才的方案)?[吧。！!\s]*', text)
        if not control:
            return None
        named = control['domain']
        frame = top_resumable_frame(state)
        wanted = (('energy' if '节能' in named else 'travel') if named else
                  (frame or {}).get('domain'))
        if not wanted:
            return None
        previous = task_message(state, wanted)
        if not previous and state.get('active_domain') != wanted:
            return None
        return Demand(domain=wanted, act='plan', intent=planning_intent(wanted),
                      relation='resume', message=previous or text, evidence=text[:300])

    def _draft_response(self, text, state, hints, profile, recurse):
        from .task_stack import top_resumable_domain
        if (state.get('energy_plan_stage') != 'draft' or state.get('energy_intake')
                or top_resumable_domain(state) != 'energy' or re.search(TRAVEL, text)):
            return None
        if is_energy_confirmation(text):
            return Demand(domain='energy', act='update', intent='energy_planning',
                          relation='continue', message=text, evidence=text[:300])
        if re.search(r'假如|如果|假设|[？?]|什么是|为什么|[吗么]|天气|出行|旅行|景点|打卡|地铁|公交', text):
            return None
        if re.fullmatch(
                r'\s*(?:好[的啊]?[,， ]*)?(?:我|那就|就|先)?'
                r'(?:直接(?:按现有信息)?(?:使用|用)(?:这份|当前|现有)?(?:家庭节能|节能)?(?:方案|计划|草案)?'
                r'|按现有(?:信息|条件|资料)(?:直接)?(?:使用|用|来)?(?:这份|当前)?(?:家庭节能|节能)?(?:方案|计划|草案)?'
                r'|先(?:用|按)(?:现有|当前|这份)(?:家庭节能|节能)?(?:信息|方案|计划|草案))[吧。！!\s]*',
                str(text or '')):
            return Demand(domain='energy', act='plan', intent='energy_planning',
                          relation='continue',
                          message=task_message(state, 'energy', fallback=text),
                          evidence=text[:300], rule='energy_use_existing_draft')
        if re.search(r'(?:把|将|调整|改|换|删|去掉|不要|不想|取消).{0,15}(?:这条|这项|第[一二三四五六七八九十\d]+[项条]|'
                     r'空调|照明|热水|节能|节水|节电|用电|用水|省电|省钱|舒适|预算|建议|方案)'
                     r'|(?:第[一二三四五六七八九十\d]+[项条]|这条建议|这个方案).{0,12}(?:已做|已全部|已经|换|改|调整|不适合|太麻烦|做不到|不方便)'
                     r'|(?:省钱|省电|省水|舒适|省事)优先', text):
            return Demand(domain='energy', act='update', intent='energy_planning',
                          relation='continue', message=text, evidence=text[:300])
        return None

    def _intake_opt_in(self, text, state, hints, profile, recurse):
        if re.fullmatch(r'\s*(?:请|我想|我要|帮我)?(?:继续)?(?:补充|完善|细化)(?:一下)?'
                        r'(?:精算信息|精细估算信息|量化信息|节能参数|家庭信息|节能信息)[。！!\s]*', text):
            return Demand(domain='energy', act='update', intent='energy_planning',
                          relation='continue', evidence=text[:300], message=text)
        return None

    def slot_answer(self, text, state=None, hints=None, profile=None, recurse=None):
        """对话动作优先:补槽位进行中时,这一轮默认属于当前槽位。

        取消 / 换话题 / 知识问答仍然逃逸(交给后面的规则链与路由器),
        否则用户一句「碳中和是什么」会被问卷吞掉。
        """
        from .dialogue_act import current as current_act
        from .patterns import is_location_question
        state = state or {}
        act = current_act(state)
        if not act:
            return None
        if re.fullmatch(r'\s*(?:取消|算了|不做了|停止|取消当前任务)[吧。！!\s]*', text):
            return None
        if is_location_question(text):
            return None
        if is_green_knowledge_query(text) or re.search(DAILY_ACTION, text):
            return None
        if re.search(r'天气|气温|下雨|下雪', text) and not re.search(TRAVEL, text):
            return None
        if self._starts_another_trip(text, state):
            return None
        domain = act.get('domain')
        # Allow explicit cross-domain switch to escape intake and push onto TaskStack
        if domain == 'travel' and re.search(ENERGY, text) and (re.search(PLAN, text) or '家庭节能' in text):
            return None
        if domain == 'energy' and re.search(TRAVEL, text) and not re.search(ENERGY, text):
            return None
        if domain == 'travel':
            return self._travel_intake_answer(text, state, hints, profile, recurse)
        if domain == 'energy':
            return self._energy_intake_answer(text, state, hints, profile, recurse)
        return None

    def _starts_another_trip(self, text, state) -> bool:
        """这一句是换目的地/要别的路线 —— 属于新的一趟行程,不是问卷答案。"""
        try:
            from agent.travel.intake import starts_another_trip
        except Exception:
            return False
        task = (state.get('task_envelopes') or {}).get('travel') or {}
        request_state = task.get('request_state') or {}
        return starts_another_trip(text, request_state)

    def _travel_intake_answer(self, text, state, hints, profile, recurse):
        """出行澄清问卷进行中:这一句是某个槽位的答案,不是新行程。

        只认本问卷当前待答的槽位;反问句放行给知识问答,换话题(天气/取消)由前置规则先拦截;
        解析不出槽位也留在出行域,由问卷自己决定重问还是停止追问。
        """
        from .dialogue_act import current as current_act
        intake = state.get('travel_intake')
        act = current_act(state)
        owns_turn = act.get('domain') == 'travel'
        if not isinstance(intake, dict):
            return None
        if not owns_turn and state.get('active_domain') != 'travel':
            return None
        queue = [field for field in (intake.get('queue') or []) if isinstance(field, str)]
        if not queue:
            return None
        if re.search(ENERGY, text) and (re.search(PLAN, text) or '家庭节能' in text):
            return None
        from agent.travel.intake import is_intake_question, is_skip_message
        if is_intake_question(text):
            return Demand(domain='general', act='explain', intent='knowledge_query',
                          relation='interrupt', evidence=text[:300], message=text)
        if is_skip_message(text):
            return Demand(domain='travel', act='update', intent='travel_planning',
                          relation='continue', evidence=text[:300], message=text)
        return Demand(domain='travel', act='update', intent='travel_planning',
                      relation='continue', evidence=text[:300], message=text)

    def _itinerary_request(self, text, state, hints, profile, recurse):
        from agent.travel.request import parse_travel_request, normalize_city, _days
        from agent.travel.state import noncommittal, request_state_for_task
        parsed = parse_travel_request(text)
        # Active route -> multi-day itinerary pivot (e.g. T01 route to Nanjing, T02 "在那边玩两天" / "玩两天")
        if (not parsed.city and state.get('active_domain') == 'travel' and not state.get('travel_intake')
                and not noncommittal(text) and not re.search(r'[?？]|不|别|取消', text)):
            task = (state.get('task_envelopes') or {}).get('travel') or {}
            if task.get('status') == 'active' and not task.get('itinerary'):
                req = request_state_for_task(task)
                city, _ = normalize_city(req.get('city') or req.get('destination'))
                pivot = re.fullmatch(
                    r'\s*(?:那|那就|如果)?(?:去(?:那边|当地|那儿|那里)|在(?:那边|当地|那儿|那里)|顺便|干脆|改为|改成)?'
                    r'(?:玩|待|游玩|留|安排)\s*([一二两三四五六七八九十\d]+)\s*(?:天|日)(?:游|行程)?[吧呢。！!\s]*',
                    str(text or ''))
                if city and pivot:
                    days = _days(pivot[1] + '天')
                    if isinstance(days, int) and 1 <= days <= 90:
                        return Demand(domain='travel', act='plan', intent='travel_planning',
                                      relation='new', evidence=text[:300],
                                      message=f'去{city}旅游{days}天', rule='route_to_itinerary_pivot')
        if parsed.kind == 'itinerary':
            return Demand(domain='travel', act='plan', intent='travel_planning',
                          relation='switch' if state.get('active_domain') not in ('', None, 'travel') else 'new',
                          evidence=text[:300], message=text, rule='itinerary_request')
        return None

    def _split_multi_request(self, text, state, hints, profile, recurse):
        if is_green_knowledge_query(text):
            return None
        if re.search(ENERGY, text) and re.search(TRAVEL, text) and re.search(r'再|同时|然后|另外|以及|先', text):
            parts = re.split(r'[，,；;]|然后|再帮我|再看看|另外', text)
            tasks = []
            for part in parts:
                dom = domain_of(part)
                if dom in ('energy', 'travel') and not any(t['domain'] == dom for t in tasks):
                    tasks.append({'domain': dom, 'message': part.strip()})
            if len(tasks) != 2:
                tasks = [{'domain': dom, 'message': text} for dom in ('travel', 'energy')]
            return Demand(domain=domain_of(text), act='clarify', intent='unknown', relation='new',
                          tasks=tasks,
                          question='你提到了出行和家庭节能。先处理哪一个？另一项我会保留。',
                          evidence=text[:300], message=text)
        return None

    def _weather_explain(self, text, state, hints, profile, recurse):
        if re.search(r'天气|气温|下雨|下雪', text) and not re.search(TRAVEL, text):
            return Demand(domain='general', act='explain', intent='knowledge_query',
                          relation='interrupt' if state.get('active_domain', '') else 'new',
                          evidence=text[:300], message=text)
        return None

    def _green_knowledge(self, text, state, hints, profile, recurse):
        if is_green_knowledge_query(text):
            return Demand(domain='general', act='explain', intent='knowledge_query',
                          relation='interrupt' if state.get('active_domain', '') else 'new',
                          evidence=text[:300], message=text)
        return None

    def _explain_negative(self, text, state, hints, profile, recurse):
        if re.search(EXPLAIN, text) or re.search(r'二十四节气|什么.*节气|节气.*是什么', text) or re.search(NEGATIVE_PLAN, text):
            return Demand(domain=domain_of(text), act='explain', intent='knowledge_query',
                          relation='interrupt' if state.get('active_domain', '') else 'new',
                          evidence=text[:300], message=text)
        return None

    def _hypothetical(self, text, state, hints, profile, recurse):
        if re.search(r'假如|假设|如果我家|如果有', text):
            return Demand(domain=domain_of(text), act='explain', intent='knowledge_query',
                          relation='interrupt' if state.get('active_domain', '') else 'new',
                          evidence=text[:300], message=text)
        return None

    def _daily_action(self, text, state, hints, profile, recurse):
        # 「根据我的画像推荐一个最适合我的低碳行动」= 单条日常小建议,
        # 不是完整家庭节能方案(见 2026-10 内测反馈)。
        # 判定细节(排除方案/计划/疑问句/出行)统一在 patterns.is_daily_action_request。
        if not is_daily_action_request(text):
            return None
        active = state.get('active_domain', '')
        return Demand(domain='general', act='advise', intent='advice_request',
                      relation='interrupt' if active else 'new',
                      evidence=text[:300], message=text, daily_action=True)

    def _clarification_answer(self, text, state, hints, profile, recurse):
        previous = state.get('last_decision') or {}
        if previous.get('act') != 'clarify' or previous.get('tasks'):
            return None
        domain = previous.get('domain')
        if domain not in ('energy', 'travel') or domain_of(text) not in ('general', domain):
            return None
        if domain == 'energy' and not re.search(r'[?？]', str(text or '')):
            if re.fullmatch(
                    r'\s*(?:好[的啊]?[,， ]*)?(?:我|那就|就|先)?'
                    r'(?:直接(?:按现有信息)?(?:使用|用)(?:这份|当前|现有)?(?:家庭节能|节能)?(?:方案|计划|草案)?'
                    r'|按现有(?:信息|条件|资料)(?:直接)?(?:使用|用|出方案|来)?(?:这份|当前)?(?:家庭节能|节能)?(?:方案|计划|草案)?'
                    r'|先(?:用|按)(?:现有|当前|这份)(?:家庭节能|节能)?(?:信息|方案|计划|草案)'
                    r'|(?:先)?不补充(?:精算信息|家庭信息|信息)?(?:了)?)[吧。！!\s]*',
                    str(text or '')):
                return Demand(domain='energy', act='plan', intent='energy_planning',
                              relation='continue', evidence=text[:300],
                              message=task_message(state, 'energy', fallback=previous.get('message') or text),
                              rule='energy_use_existing_draft')
            if re.fullmatch(
                    r'\s*(?:我|还是|仍要|继续|去|要)?(?:继续)?补充(?:某项|一下)?(?:精算信息|量化信息|家庭信息|节能参数|信息)[吧。！!\s]*',
                    str(text or '')):
                return Demand(domain='energy', act='update', intent='energy_planning',
                              relation='continue', evidence=text[:300], message='补充精算信息',
                              rule='intake_opt_in')
        if re.search(r'制定.*方案|定制|做.*方案|按.*画像|根据.*(?:情况|画像).*方案|个性化方案', text) or re.fullmatch(r'\s*(?:要|做|选)?(?:方案|计划|规划)[吧。!！\s]*', text):
            return Demand(domain=domain, act='plan', intent=planning_intent(domain),
                          relation='continue', evidence=text[:300],
                          message=(previous.get('message') or '') + '\n用户确认：' + text)
        if re.search(r'了解.*知识|知识.*咨询|先.*解释', text):
            return Demand(domain=domain, act='explain', intent='knowledge_query',
                          relation='continue', evidence=text[:300],
                          message=(previous.get('message') or '') + '\n用户选择了解知识：' + text)
        return None

    def _explicit_plan(self, text, state, hints, profile, recurse):
        # 明确规划请求在模型分类前执行,防模型失败后反复询问已经表达的意图。
        domain = domain_of(text)
        if domain == 'energy' and (re.search(PLAN, text) or text.strip() in ('节水', '节电', '家庭节能')):
            active = state.get('active_domain')
            return Demand(domain=domain, act='plan', intent='energy_planning',
                          relation='continue' if active == domain else 'switch' if active else 'new',
                          evidence=text[:300], message=text)
        return None

    def _energy_intake_answer(self, text, state, hints, profile, recurse):
        # 节能补数问卷(P17)进行中:把任意非换话题的回答继续当作 energy/update,
        # 交给 core._handle_energy_intake_answer 解析并写回画像。
        # 换话题(天气/知识/假设/明确重新规划/继续)由前置规则先行拦截。
        from .dialogue_act import current as current_act
        intake = state.get("energy_intake")
        act = current_act(state)
        owns_turn = act.get('domain') == 'energy'
        if not intake:
            return None
        if not owns_turn and state.get("active_domain", "") != "energy":
            return None
        if state.get('intake_paused') and not owns_turn:
            return None
        # 「暂停」只是"先答完插话",不是死掉:只要这句话能解析成当前项的答案,
        # 问卷就继续(2026-11-20 线上会话:插话后问卷停摆)。
        # 换话题守卫(2026-10 内测):问卷进行中,明确的日常小建议/知识问答/出行/天气
        # 不该被当成"补数回答"吞掉。这些前置规则已先试过,能到这里说明是它们未命中的
        # 变体(如"给我一个今天就能完成的低碳小行动"被 intake 答成"空调开几度?")。
        if re.search(DAILY_ACTION, text) or is_green_knowledge_query(text):
            return None
        if re.search(TRAVEL, text) or re.search(r'天气|气温|下雨|下雪', text):
            return None
        # A pending questionnaire does not own arbitrary new chat. Only a
        # valid answer, an explicit skip/unknown, or field-qualified update
        # can consume its next slot.
        from agent.energy.intake import strict_intake_answer, intake_reply_control, is_intake_question
        queue = intake.get('queue') or []
        index = intake.get('index', 0)
        field = queue[index] if isinstance(index, int) and 0 <= index < len(queue) else None
        if is_intake_question(text):
            return Demand(domain='general', act='explain', intent='knowledge_query',
                          relation='interrupt', evidence=text[:300], message=text)
        if not (hints or intake_reply_control(field, text)
                or field and strict_intake_answer(field, text, hints) is not None):
            return None
        return Demand(domain="energy", act="update", intent="energy_planning",
                      relation="continue", evidence=text[:300], message=text)

    def _fill_slot(self, text, state, hints, profile, recurse):
        active = state.get('active_domain', '')
        expected = state.get('expected_slot')
        if state.get('intake_paused'):
            return None
        if active == 'energy' and expected == 'family_size' and re.fullmatch(r'[一二三四五六七八九十两\d]+(?:个人|个|人|口)?[。\s]*', text):
            return Demand(domain='energy', act='update', intent='energy_planning',
                          relation='continue', evidence=text[:300], message=text)
        if active == 'energy' and (hints or re.search(r'太麻烦|换一个|不合适|做不到|不舒服', text)) and domain_of(text) != 'travel':
            if not hints:
                return Demand(domain='energy', act='clarify', intent='unknown', relation='continue',
                              question='你指的是哪条节能建议？也可以告诉我哪里麻烦，我会据此调整。',
                              evidence=text[:300], message=text)
            return Demand(domain='energy', act='update', intent='energy_planning',
                          relation='continue', evidence=text[:300], message=text)
        return None
