"""Central loop: reason → plan → act → observe → evaluate, across one turn.

The loop is request-local. It never stores an executable closure, and a later
turn rebuilds it from the persisted task state.
"""
from agent.loop.observations import document_state, has_hits, is_subquery, merge_documents
from agent.loop.harness import Decision, Harness, LoopRejected
from agent.run_context import checkpoint_current_run
from agent.trace import JobCancelled
from agent.turn_runtime import LABELS, PolicyViolation, call


def _stop_errors():
    from agent.provider_runtime import RUN_STOP_ERRORS
    return (PolicyViolation, JobCancelled, *RUN_STOP_ERRORS)


class CentralLoop:
    MAX_ITERATIONS = 6

    def __init__(self, *, goal, trace=None, decider=None, harness=None):
        self.goal = dict(goal)
        self.trace = trace
        self.harness = harness or Harness()
        self.decider = decider
        self.evidence = {}
        self.outcomes = {}
        self.ledger = []
        self.iterations = 0
        self.model_decisions = 0
        self.branches = []
        self.first_search = {}
        self.reviews = []
        self.replans = []
        self.topics = []
        self.proposal_status = 'rules'

    def attach(self, scheduler):
        scheduler.loop = self
        return self

    def record(self, action, outcome):
        """Called by the scheduler for every action of the turn."""
        self.ledger.append({'action': action, 'outcome': outcome})

    def _event(self, label, detail, status='done'):
        if self.trace is not None:
            self.trace.add('react', label, detail, status=status)

    def _decide(self, message, required, optional, offered):
        if self.decider is None or not offered:
            return list(optional)
        from agent.loop.deciders import ModelDecider
        from agent.loop.review import question_terms
        if (isinstance(self.decider, ModelDecider) and self.goal.get('domain') == 'general'
                and self.first_search.get('status') in ('done','skipped')
                and not self.first_search.get('verified_current')):
            terms = question_terms(message)
            if len(terms) >= 2:
                self.topics = terms
        chosen = self.decider.propose(
            message, optional=offered, taken=required,
            required=tuple(item.action for item in required),
            observation=dict(self.first_search), **({'phase':'multi'} if self.topics else {}))
        self.proposal_status = getattr(self.decider, 'proposal_status', 'rules')
        return list(optional) if chosen is None else chosen

    def _branch(self, action, outcome, reason):
        self.branches.append({'action': action, 'decision': outcome})
        self._event('根据检索结果调整计划', {
            'summary': reason,
            'public_args': dict(self.branches[-1])}, 'skipped' if outcome == 'skip' else 'done')

    def gather(self, adapters, *, message, required=(), optional=()):
        """Observe required actions before choosing and conditionally running follow-ups."""
        required, optional = list(required), list(optional)
        if not required and not optional:
            return self.evidence
        mandatory = {item.action for item in required}
        self._event('判断目标与信息缺口', {
            'summary': '先检查必要资料，再根据实际命中情况选择补充来源。',
            'public_args': {'domain': self.goal.get('domain'),
                            'required': [item.action for item in required],
                            'optional': [item.action for item in optional]}})
        admitted = []
        for item in required:
            admitted.append(self.harness.admit(item, admitted, required=mandatory))
            if self.iterations >= self.MAX_ITERATIONS:
                self._event('达到循环上限', {'summary': '本轮取证已停止。'}, 'skipped')
                return self.evidence
            yield from self._execute(item, adapters)

        offered = [item.action for item in optional if item.action != 'knowledge.refine']
        if 'knowledge.search' in self.outcomes:
            self.first_search = document_state(self.evidence.get('knowledge.search'),
                                               self.outcomes['knowledge.search'])
            if (self.decider and 'knowledge.refine' in adapters and
                    self.first_search['status'] in ('done', 'skipped') and
                    not self.first_search['verified_current'] and len(str(message).strip()) > 2):
                offered.append('knowledge.refine')
        if not offered or self.iterations >= self.MAX_ITERATIONS:
            return self.evidence
        chosen = yield call('loop.decide', self._decide, message, tuple(admitted), tuple(optional), offered)
        selected = []
        # Check dependency against the immediately preceding proposal. If a
        # rejected call was between them, never silently retarget the branch.
        previous_valid = False
        for item in chosen or ():
            try:
                if (not isinstance(item, Decision) or not isinstance(item.action, str)
                        or item.action not in offered or item.after_empty and not previous_valid):
                    raise LoopRejected('action not offered or dependency absent')
                checked = self.harness.admit(item, admitted, required=mandatory)
                if checked.action == 'knowledge.refine' and not is_subquery(
                        checked.arguments['query'], message):
                    raise LoopRejected('ungrounded subquery')
            except LoopRejected:
                previous_valid = False
                self._event('拦截无效取证请求', {'summary': '行动不符合当前条件，已跳过。'}, 'skipped')
                continue
            admitted.append(checked)
            selected.append(checked)
            previous_valid = True

        self.model_decisions += sum(1 for item in selected if item.origin == 'model')
        self._event('更新本轮计划', {
            'summary': ' → '.join(('未命中再' if item.after_empty else '') + LABELS[item.action]
                                  for item in selected) or '当前没有额外的工具提议。',
            'public_args': {'plan': [item.action for item in selected],
                            'origins': [item.origin for item in selected],
                            'first_search': dict(self.first_search)}})
        import os as _os
        prefetched: dict = {}
        if (self.decider is None
                and _os.getenv('GREEN_AGENT_LOOP_PARALLEL_GATHER', '1').strip().lower() in ('1', 'true', 'on')
                and len(selected) >= 2
                and all(not it.after_empty and it.action in adapters for it in selected)):
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(4, len(selected))) as _pool:
                _futs = {it.action: _pool.submit(adapters[it.action], **it.arguments) for it in selected}
                for _act, _fut in _futs.items():
                    try:
                        prefetched[_act] = (True, _fut.result())
                    except Exception as _exc:
                        prefetched[_act] = (False, _exc)
        for index, item in enumerate(selected):
            if self.iterations >= self.MAX_ITERATIONS:
                break
            if item.after_empty:
                prev = selected[index - 1].action
                if has_hits(prev, self.evidence.get(prev)):
                    self._branch(item.action, 'skip', '上一项已有结果，跳过备用的' + LABELS[item.action] + '。')
                    continue
                self._branch(item.action, 'execute', '上一项未取得资料，改为' + LABELS[item.action] + '。')
            elif item.action == 'knowledge.refine':
                self._branch(item.action, 'execute', '首查缺少当前已核实资料，按问题中的关键词补查一次。')
            if item.action in prefetched:
                _ok, _val = prefetched[item.action]
                _adp = (lambda _v=_val: _v) if _ok else (lambda _e=_val: (_ for _ in ()).throw(_e))
                yield from self._execute(item, {item.action: lambda *_a, **_kw: _adp()})
            else:
                yield from self._execute(item, adapters)
            if (index == 0 and self.topics and len(selected) == len(chosen or ())
                    and self.proposal_status == 'accepted' and item.origin == 'model'
                    and (len(selected) == 1 or not selected[1].after_empty)
                    and (yield from self._replan(item, selected, adapters, offered, admitted, mandatory))):
                return self.evidence

        if (self.goal.get('domain') == 'general' and self.proposal_status == 'accepted'
                and len(selected) == len(chosen or ()) and self.first_search
                and self.first_search['status'] in ('done', 'skipped')
                and not self.first_search['verified_current']):
            yield from self._review(message, adapters, offered, admitted, mandatory, len(selected))
        return self.evidence

    def _replan(self, first, selected, adapters, offered, admitted, mandatory):
        """Let actual observations replace a tentative second action, within the same two slots."""
        from agent.run_context import current_run
        remaining = sorted((set(offered) & set(adapters) & {'graph.read','knowledge.refine'}) - set(self.outcomes))
        prior = admitted[:len(admitted)-len(selected)+1]
        owner = current_run()
        if (not remaining or self.iterations >= self.MAX_ITERATIONS or len(prior) >= self.harness.max_actions
                or self.harness.max_model_actions < 2 or owner and (
                    owner.budget.remaining_seconds < self.decider.min_remaining_seconds or
                    owner.budget.model_calls + self.decider.model_reserve > owner.budget.max_model_calls)):
            return False
        docs = self.documents()
        covered = [t for t in self.topics if any(t in str(getattr(d,'content',''))[:2000] for d in docs)]
        verified = [t for t in covered if any(t in str(getattr(d,'content',''))[:2000] and
                    (getattr(d,'metadata',None) or {}).get('evidence_status') == 'verified_current' for d in docs)]
        if verified == self.topics:
            self._event('资料已覆盖全部主题', {'summary':'核实资料已齐，停止额外取证。'})
            return True
        hits = (self.evidence.get('graph.read') or {}).get('hits') or []
        from knowledge.semantic_edges import LABELS as predicates
        links = [[edge.get('from'),edge.get('kind'),edge.get('to')]
                 for h in hits[:3] if isinstance(h,dict) for edge in (h.get('relations') or [])[:3]
                 if isinstance(edge,dict) and edge.get('from') in self.topics and edge.get('to') in self.topics
                 and isinstance(edge.get('kind'),str) and edge['kind'] in predicates][:3]
        observation = dict(topics=self.topics, covered=covered, verified=verified,
                           unverified_links=links,
                           previous=first.action, outcome=self.outcomes[first.action],
                           graph_hits=len(hits), relations=sum(len(h.get('relations') or []) for h in hits if isinstance(h,dict)),
                           pending=selected[1].action if len(selected)>1 else None)
        choices = yield call('loop.replan', self.decider.propose, '、'.join(self.topics),
                             optional=remaining, taken=prior, required=mandatory,
                             observation=observation, phase='replan')
        valid = choices is not None and self.decider.proposal_status == 'accepted'
        chosen = choices[0] if choices else None
        if chosen and (chosen.action not in remaining or chosen.after_empty or
                       chosen.arguments.get('query') not in self.topics):
            valid = False
        action = ('stop' if not chosen else chosen.action) if valid else 'fallback'
        detail = dict(observation, decision=action)
        self.replans.append(detail)
        self._event('根据新证据重新决策', {
            'summary': ('模型选择' + LABELS[action] if action in remaining else
                        '模型决定结束补查。' if valid else '未得到有效选择，保留原受限计划。'),
            'public_args': detail})
        if not valid:
            return False
        if chosen:
            self.harness.admit(chosen, prior, required=mandatory)
            self._branch(action, 'execute', '模型根据上一项的实际结果选择了' + LABELS[action] + '。')
            yield from self._execute(chosen, adapters)
        self.model_decisions = 1 + int(bool(chosen))
        return True

    def _review(self, message, adapters, offered, admitted, mandatory, used):
        from agent.loop.review import REASONS, next_evidence
        from agent.run_context import current_run

        # Model choices and local adjustments share two optional slots. A
        # conditional skip still consumes its slot, preserving model intent.
        for _ in range(min(2, self.harness.max_model_actions) - used):
            checkpoint_current_run()
            owner = current_run()
            if (self.iterations >= self.MAX_ITERATIONS or len(admitted) >= self.harness.max_actions
                    or owner and owner.budget.remaining_seconds < 8):
                break
            remaining = (set(offered) & set(adapters) & {'knowledge.refine', 'graph.read'}) - set(self.outcomes)
            if not remaining:
                break
            item, reason = yield call('loop.review', next_evidence, message, self.documents(),
                                      self.evidence.get('graph.read') or {}, remaining)
            if item is not None:
                if item.action not in remaining or (item.action == 'knowledge.refine'
                        and not is_subquery(item.arguments['query'], message)):
                    raise PolicyViolation('invalid adaptive read')
                self.harness.admit(item, admitted, required=mandatory)
            detail = {'action': item.action if item else 'stop', 'reason': reason}
            self.reviews.append(detail)
            self._event('核对证据覆盖并调整行动', {
                'summary': REASONS[reason], 'public_args': dict(detail, origin='controller')})
            if item is None:
                break
            admitted.append(item)
            self._branch(item.action, 'execute', REASONS[reason])
            yield from self._execute(item, adapters)

    def _execute(self, decision, adapters):
        self.iterations += 1
        checkpoint_current_run()
        name = decision.action
        adapter = adapters.get(name)
        if adapter is None:
            self.outcomes[name] = 'unavailable'
            self._observe(decision, '取证工具当前不可用。', 'skipped')
            return
        try:
            value = yield call(name, adapter, **decision.arguments)
            summary, status = self._summarize(name, value)
        except _stop_errors():
            raise
        except Exception:
            self.evidence[name] = None
            self.outcomes[name] = 'failed'
            self._observe(decision, '未完成，本轮不引用该项结果。', 'error')
            return
        self.evidence[name] = value
        self.outcomes[name] = status
        self._observe(decision, summary, status)

    def documents(self):
        primary = self.evidence.get('knowledge.search') or []
        extra = self.evidence.get('knowledge.refine')
        return merge_documents(primary, extra) if extra else primary

    def _observe(self, decision, summary, status):
        self._event('获得观测：' + LABELS.get(decision.action, decision.action), {
            'summary': summary,
            'public_args': {'action': decision.action, 'origin': decision.origin,
                            'evidence': self.harness_evidence(decision.action)}},
            status=status)

    def harness_evidence(self, action):
        from agent.loop.actions import ACTIONS
        spec = ACTIONS.get(action)
        return spec.evidence if spec is not None else 'unknown'

    @staticmethod
    def _summarize(action, value):
        if action in ('knowledge.search', 'knowledge.refine'):
            return f'取得 {len(value or [])} 条文档。', 'done' if value else 'skipped'
        if action == 'memory.recall':
            return f'召回 {len(value or [])} 条记忆线索。', 'done' if value else 'skipped'
        if action == 'graph.read':
            status = (value or {}).get('status')
            hits = len((value or {}).get('hits') or [])
            return (f'图谱返回 {hits} 篇文档；词面关联未经核实。' if status == 'ok'
                    else '图谱无匹配术语或暂不可用。'), 'done' if status == 'ok' and hits else 'skipped'
        if action == 'wiki.read':
            pages = len((value or {}).get('sources') or [])
            return (f'召回 {pages} 个 Wiki 页面。' if (value or {}).get('enabled')
                    else 'Wiki 未启用或暂不可用。'), 'done' if pages and (value or {}).get('enabled') else 'skipped'
        return '已完成。', 'done'

    def evaluate(self, decision, response):
        """Record whether the turn's goal was reached, and why."""
        info = getattr(response, 'personalization_info', None) or {}
        validation = (info.get('domain_execution') or {}).get('validation') or {}
        summary = {
            'ask_user': '目标尚未完成：缺少必要条件，已暂停并等待用户补充。',
            'partial': '目标部分完成：已交付核验范围内的结果，缺口已标明。',
            'failed': '目标未完成：本轮没有生成有效回答。',
            'deliver': '目标已完成：证据在核验范围内齐备。',
        }.get(decision, '本轮已结束。')
        if decision == 'deliver' and validation.get('status') != 'complete':
            summary = '已完成本轮回答，资料适用范围见各项取证结果。'
        elif validation.get('status') == 'partial' and decision != 'ask_user':
            summary = '仅交付已核验部分，仍有信息缺口。'
        self._event('评估目标完成度', {
            'summary': summary,
            'public_args': {'decision': decision, 'validation': validation.get('status'),
                            'problems': list(validation.get('problems') or [])[:5],
                            'evidence_actions': len(self.outcomes),
                            'model_decisions': self.model_decisions}},
            status='waiting_user' if decision == 'ask_user' else 'error' if decision == 'failed' else 'done')

    def report(self):
        return {'version': 1, 'iterations': self.iterations,
                'decider': 'model' if self.model_decisions or self.proposal_status == 'accepted' else 'rules',
                'reviews': list(self.reviews), 'replans': list(self.replans), 'proposal_status': self.proposal_status,
                'evidence': dict(self.outcomes), 'actions': len(self.ledger),
                'first_search': dict(self.first_search), 'branches': list(self.branches)}
