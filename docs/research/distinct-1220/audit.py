import sqlite3,json,collections,re
def rows(db,q):return sqlite3.connect('file:data-prod/'+db+'.db?mode=ro',uri=True).execute(q)
def slots(j):
 for d in j.get('days',[]):
  for e in sorted(d.get('places',[])+d.get('unresolved_places',[]),key=lambda e:e.get('place_index',99)):
   if e.get('selection_status')=='user_confirmed' or e.get('provenance')=='user_constraint':continue
   yield (d.get('day'),e.get('place_index')),e.get('candidate_alternatives') or ([e] if e.get('id') else [])
counts=collections.Counter()
for x, in rows('short_term','select payload from conversations'):
 counts['sessions']+=1
 for m in json.loads(x):
  counts['messages']+=1
  if re.search('景点|游玩|景区|行程',str(m.get('content',''))):counts['messages_with_trip_terms']+=1
for x, in rows('dialogue_state','select state from dialogue_state'):
 counts['states']+=1
 if 'candidate_alternatives' in x:counts['states_with_candidate_field']+=1
def family(n):
 return re.sub(r'(?:[（(].*|[东西南北新老总本]馆$|[-－—].*)','',n)
last=None
for cid,s,dt in rows('stream_runs',"select conversation_id,result_json,updated_at from stream_runs order by updated_at desc"):
 counts['runs']+=1
 t=json.loads(s or '{}').get('tool_result') or {}
 if not isinstance(t,dict):continue
 j=t.get('itinerary') or {}
 if j.get('choice_stage')!='stop':continue
 k,l=next(slots(j),(None,[]))
 counts['choice_turns']+=1
 if last is None:last=__import__('datetime').datetime.fromtimestamp(dt).isoformat(timespec='minutes')
 counts['options_'+str(len(l))]+=1
 if len(l)>1:
  counts['duplicate_name_turns']+=int(len(set(p['name'] for p in l))<len(l))
  counts['single_stem_turns']+=int(len(set(family(p['name']) for p in l))==1)
  counts['duplicate_id_turns']+=int(len(set(p['id'] for p in l))<len(l))
print(json.dumps(dict(counts,last_choice_local=last),indent=2))
