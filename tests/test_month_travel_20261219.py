from datetime import date
from copy import deepcopy
import pytest
from agent.travel import journey, intake, request
from tests.test_itinerary_journey_20261029 import journey_provider, model, TEXT


def test_date_slot_does_not_replace_destination_or_days(monkeypatch):
    monkeypatch.setattr(intake,'_today',lambda:date(2026,12,19))
    assert intake.parse_date('明天不行，改到下周一')=='2026-12-21'
    assert intake.parse_date('大后天')=='2026-12-22'
    assert not request.parse_travel_request('日期改到下周一').destination
    assert not request.parse_travel_request('12月21日').days
    assert request.parse_travel_request('杭州玩两天').days==2


@pytest.mark.parametrize('change',['none','new_task','old','version_gap','ambiguous'])
def test_same_journey_verified_stops_only(journey_provider,change):
    m=model(choice_first=True,user_constraint_text=TEXT)
    prev=journey.build_journey(m,TEXT)
    first=prev['days'][0]['places'][0]
    m.update(confirmed_places={'1':{'1':dict(first,selection_status='user_confirmed',city='杭州')}},
             task_version=2,_selected_stop=True)
    if change=='new_task':m['task_id']='new'
    if change=='version_gap':m['task_version']=3
    for day in prev['days']:
        if change=='old':day['observed_at']=0
        if change=='ambiguous':
            for p in day['places']:p['candidate_alternatives']=[deepcopy(p)]
    count=len(journey_provider.requests)
    current=journey.build_journey(m,TEXT,previous=prev)
    assert current['choice_progress']==dict(confirmed=1,total=4,remaining=3)
    assert not any(day['legs'] for day in current['days'])
    if change=='none':
        assert current['coverage']['reused_pending_places']==3
        assert len(journey_provider.requests)==count
        assert current['days'][0]['places'][1]['verified_at']==prev['days'][0]['places'][1]['verified_at']
    else:
        assert current['coverage']['reused_pending_places']==0
        assert len(journey_provider.requests)>count


from tests.test_agent_stage_tasks_loop11 import runtime
from tests.test_itinerary_time_bound_loop43 import long_day


def test_default_intake_is_not_a_finished_route(runtime, monkeypatch):
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'true')
    result = runtime.agent.chat_enhanced('synthetic-a', '杭州一日游', start_new=True)
    assert result.personalization_info['travel_intake_active']
    assert result.personalization_info['run']['status'] == 'waiting_user'
    assert not result.tool_result


def test_long_day_before_consent_waits_and_does_not_issue_report(runtime, monkeypatch):
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'false')
    long_day(runtime, monkeypatch)
    result = runtime.agent.chat_enhanced('synthetic-a', '杭州一日游', start_new=True)
    info = result.personalization_info
    assert info['time_execution']['status'] == 'exceeds_day'
    assert info['run']['status'] == 'waiting_user'
    assert info['travel_stage'] != 'confirmed' and not info.get('html_report_url')
    assert '超过24小时' in result.message
