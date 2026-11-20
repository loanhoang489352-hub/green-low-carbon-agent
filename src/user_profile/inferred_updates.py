"""Store topic signals separately from confirmed personal facts."""
from copy import deepcopy
from datetime import datetime, timezone


def apply_inferred_learning(manager, user_id, analysis):
    if not manager or not user_id or user_id == 'anonymous':
        return {}
    result = {}
    def mutate(profile):
        learned = deepcopy(profile.get('preference_learning') or {})
        now = datetime.now(timezone.utc).isoformat()
        rejected = set(learned.get('rejected_topics') or [])
        confirmed = set(learned.get('confirmed_interests') or [])
        inferred = list(learned.get('inferred_interests') or [])
        confidence = deepcopy(learned.get('learning_confidence') or {})
        detected = []
        for item in (analysis.get('detected_interests') or [])[:2]:
            if not isinstance(item, (tuple, list)) or len(item) < 2:
                continue
            name, score = item[0], item[1]
            if not isinstance(name, str) or name in rejected or name in confirmed:
                continue
            try:
                score = max(0.0, min(1.0, float(score)))
            except (ValueError, TypeError):
                continue
            detected.append(name)
            if name not in inferred:
                inferred.append(name)
            confidence[name] = {'score': score, 'source': 'topic_learning',
                                'status': 'inferred', 'observed_at': now}
        learned['inferred_interests'] = [name for name in inferred if name not in rejected and name not in confirmed][-8:]
        learned['learning_confidence'] = confidence
        attributes = deepcopy(learned.get('inferred_attributes') or {})
        signals = [('knowledge_level', analysis.get('knowledge_signals'), 'level', .5),
                   ('behavior_stage', analysis.get('behavior_indicators'), 'stage', .6)]
        for field, values, value_key, threshold in signals:
            signal = values[0] if values and isinstance(values[0], dict) else {}
            if signal.get('confidence', 0) > threshold and signal.get(value_key):
                attributes[field] = {'value': signal[value_key], 'confidence': signal['confidence'],
                                     'source': 'topic_learning', 'status': 'inferred', 'observed_at': now}
        learned['inferred_attributes'] = attributes
        if not detected and attributes == (profile.get('preference_learning') or {}).get('inferred_attributes', {}):
            return False
        profile['preference_learning'] = learned
        result.update({'inferred_interests': detected, 'inferred_attributes': attributes})

    if not manager.mutate_profile(user_id, mutate):
        raise RuntimeError('画像推测信息保存失败')
    return result
