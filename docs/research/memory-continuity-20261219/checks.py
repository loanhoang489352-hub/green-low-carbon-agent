"""Verification receipts for the frozen mirror. No personal data."""
import json, pathlib, hashlib, re
path=pathlib.Path
work=path('.dev-run/continuity-delivery-1219')
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):
    return p.read_text(encoding='utf-8-sig')
candidate=json.loads(read(work/'candidate.json'))
root=path(candidate['record']['release'])
rid=root.name
mirror=work/('verify-'+rid)
assert sha(mirror/'manifest.json')==candidate['manifest_sha256']==sha(root/'manifest.json')
files=json.loads(read(root/'manifest.json'))['files']
for f,meta in files.items():
    assert sha(mirror/f)==meta['sha256']==sha(root/f), f
suites={'venv': (63, 'tests/test_memory_delivery_20261219.py tests/test_codex_memory_task_stack_20261219.py tests/test_memory_session_link_20261219.py tests/test_memory_task_resume_20261219.py tests/test_rag_evidence_contract.py tests/test_wiki_retrieval.py tests/test_wiki_retrieval_store_integration.py'), 'final526': (526, 'tests/test_chat_context_trace.py tests/test_context_compactor.py tests/test_dialogue_history_preservation.py tests/test_central_loop_20261213.py tests/test_conv_history_cancel_stream.py tests/test_profile_context_core_20261022.py tests/test_energy_handler_loop12.py tests/test_codex_memory_task_stack_20261219.py tests/test_codex_cognitive_engine_20261218.py tests/test_travel_context_targeted_20261103.py tests/test_memory_session_link_20261219.py tests/test_memory_task_resume_20261219.py tests/test_command_receipts_loop8.py tests/test_command_recovery_loop9.py tests/test_context_pack_logic_20261023.py tests/test_energy_intake_persistence.py tests/test_energy_intake.py tests/test_knowledge_ontology.py tests/test_profile_wiki.py tests/test_session_state_20261212.py tests/test_stream_runs.py tests/test_structured_memory_and_obsidian_sync_20261211.py tests/test_tool_permission.py tests/test_travel_energy_staged_lifecycle_20261218.py tests/test_travel_report_followup_20261208.py tests/test_history_readonly_loop10.py tests/test_history_retention_loop53.py tests/test_context_builder.py tests/test_memory_delivery_20261219.py'), 'knowledge': (143, 'tests/test_p4h_working_memory.py tests/test_rag_evidence_contract.py tests/test_wiki_retrieval_store_integration.py tests/test_wiki_retrieval.py tests/test_obsidian_writer.py tests/test_ontology.py tests/test_wiki_api.py tests/test_wiki_edits.py')}
browser={'memory_continuity_ui_20261219':'ALL WAVE 1 BROWSER ASSERTIONS PASSED','staged_ux_studio_ui_20261218':'ALL STAGED UX STUDIO CHECKS PASSED','codex_stream_ui_20261217':'PASS: Codex streaming UI verified','chat_mixer_theory_ui_20261218':'CHAT_MIXER_THEORY_UI_ALL_PASS'}
results={}
for suite,(count,paths) in suites.items():
    log=work/(suite+'.log')
    s=read(log)
    assert ('rootdir: '+str(mirror.resolve())).casefold() in s.casefold()
    assert re.search(r'\b'+str(count)+r' passed\b',s) and 'FAILED ' not in s and not re.search(r'\d+ (failed|skipped|errors?)\b',s), suite
    for f in paths.split():
        assert sha(mirror/f)==sha(path(f)),f
        assert path(f).name in s
    results[suite]=dict(passed=count,files=paths.split(),log_sha256=sha(log))
for suite,marker in browser.items():
    log=work/(suite+'.log')
    f=path('tests')/(suite+'.cjs')
    assert sha(mirror/f)==sha(f) and marker in read(log)
    assert log.stat().st_mtime>(root/'manifest.json').stat().st_mtime
    results[suite]=dict(passed=True,log_sha256=sha(log))
assert rid in read(work/'staged_ux_studio_ui_20261218.log')
receipt=dict(release_id=rid,manifest_sha256=candidate['manifest_sha256'],files_verified=len(files),passed=True,results=results)
(work/'checks.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
print(rid,len(files),'files, all checks passed')

