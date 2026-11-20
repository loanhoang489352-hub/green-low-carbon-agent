"""Per-request commit receipts. Trace objects belong to one chat, never one user."""
from copy import deepcopy


def record_commit(trace, *, updated_fields=(), saved=True, revision=None, candidate_count=0):
    if trace is None:
        return
    records = getattr(trace, '_profile_commits', None)
    if records is None:
        records = trace._profile_commits = []
    records.append({'updated_fields': list(updated_fields), 'saved': bool(saved),
                    'revision': revision, 'candidate_count': candidate_count})


def commit_receipt(trace):
    records = getattr(trace, '_profile_commits', [])
    fields = list(dict.fromkeys(field for r in records if r['saved'] for field in r['updated_fields']))
    failed = any(not r['saved'] for r in records)
    revision = next((r['revision'] for r in reversed(records) if r['saved'] and r.get('revision')), None)
    return deepcopy({'status': 'failed' if failed else 'saved' if fields else 'unchanged',
                     'updated_fields': fields, 'revision': revision,
                     'partial': bool(failed and fields),
                     'mode': 'preview' if getattr(trace, '_profile_preview', False) else 'persistent'})
