"""Offline review and staged activation of scoped agent lessons.

Example: python scripts/experience_review.py --help
This command never reads user feedback prose or sends data to a model.
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from agent.experience import ExperienceStore  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description='Evidence-gated agent experience review')
    parser.add_argument('--db', help='isolated experience SQLite path; defaults to DATA_DIR')
    sub = parser.add_subparsers(dest='action', required=True)
    triage = sub.add_parser('triage', help='link negative feedback, terminal run and failing JUnit case')
    for flag in ('lesson-code', 'case-id', 'feedback-db', 'feedback-id', 'run-db',
                 'run-id', 'user-id', 'conversation-id', 'junit-report', 'junit-case'):
        triage.add_argument('--' + flag, required=True)
    test = sub.add_parser('test', help='register one independently passing JUnit case')
    for flag in ('evidence-id', 'lesson-code', 'case-id', 'report-path', 'case-name'):
        test.add_argument('--' + flag, required=True)
    verify = sub.add_parser('verify', help='verify unseen task and old success case IDs')
    verify.add_argument('--lesson-code', required=True)
    verify.add_argument('--holdout-id', action='append', required=True)
    verify.add_argument('--regression-id', action='append', required=True)
    activate = sub.add_parser('activate', help='activate a verified version or restore a prior one')
    activate.add_argument('--lesson-code', required=True)
    activate.add_argument('--version', type=int)
    revoke = sub.add_parser('revoke', help='immediately revoke the active lesson')
    revoke.add_argument('--lesson-code', required=True)
    readiness = sub.add_parser('promotion-readiness', help='inspect multi-case Prompt/Skill review threshold')
    readiness.add_argument('--lesson-code', required=True)
    sub.add_parser('inbox', help='read de-identified pending/retracted correction counts')
    args = parser.parse_args(argv)
    store = ExperienceStore(args.db)
    if args.action == 'triage':
        result = store.record_triaged_case(
            lesson_code=args.lesson_code, case_id=args.case_id,
            feedback_db=args.feedback_db, feedback_id=args.feedback_id,
            run_db=args.run_db, run_id=args.run_id, user_id=args.user_id,
            conversation_id=args.conversation_id, junit_report=args.junit_report,
            junit_case=args.junit_case)
    elif args.action == 'test':
        result = {'outcome': store.record_test_report(
            evidence_id=args.evidence_id, lesson_code=args.lesson_code, case_id=args.case_id,
            report_path=args.report_path, case_name=args.case_name)}
    elif args.action == 'verify':
        store.verify(args.lesson_code, holdout_ids=args.holdout_id, regression_ids=args.regression_id)
        result = {'status': 'verified', 'code': args.lesson_code}
    elif args.action == 'activate':
        store.activate(args.lesson_code, args.version)
        result = {'status': 'active', 'code': args.lesson_code, 'version': args.version}
    elif args.action == 'revoke':
        store.revoke(args.lesson_code)
        result = {'status': 'revoked', 'code': args.lesson_code}
    elif args.action == 'inbox':
        result = store.inbox_summary()
    else:
        result = store.promotion_readiness(args.lesson_code)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
