"""Explicit allow-list. No real conversations, lab logs, raw survey records or production code."""
from pathlib import Path
from exclusion import private_terms, check_text
import hashlib,zipfile,json,csv,os,sys,re,tempfile,subprocess
W=Path(__file__).resolve().parent
ROOT=W.parents[2]
S=ROOT/'.dev-run'/W.name
O=ROOT/'output'/W.name
O.mkdir(parents=True,exist_ok=True)
def pack():
    names=['verify.py','rerun_survey.py','replay.py','visibility.py','sensitivity.py','single_axis.py','external.py',
          'check_external.py','opportunities.py','floor.py','allocation_audit.py','refit.py','capacity.py','list_bounds.py','matching.py','matching_check.py','home_ceiling.py','home_check.py','mentions.py','mentions_check.py']
    names += [k+'.json' for k in ('external external_check opportunities floor allocation_audit refit capacity list_bounds matching matching_check home_ceiling home_check mentions mentions_check scope edits_protocol '
          'edits targeted probes boundaries chain_protocol chain weights grid six single_axis sensitivity pinned cross_release').split()]
    names += [k+'.csv' for k in ('scope_rows priorities targeted2 targeted3 edits_cases phrases_both chain_events '
          'chain_outcomes case_inputs action_basis grid_delete grid_metrics grid_pool grid_priors path_check six_delete six_metrics six_pool six_priors').split()]
    names += [k+'.py' for k in 'demo pathcheck ask trees anchors restricted standby'.split()]
    names += [k+'.json' for k in 'pathway_pins standby asking ask_check anchor_check restricted_checks evidence_index'.split()]
    names += [k+'.csv' for k in 'standby_cells standby_input registration reason_bits reason_pair stage_path stage_controls priority_path posterior evidence_path valuation_path valuation_basis anchor_orders ask_orders'.split()]
    assert len(names)==len(set(names))
    items={k:(W/k).read_bytes() for k in names}
    items['README.md']=(W/'annex_readme.md').read_bytes()
    items['requirements.txt']=b'numpy==2.4.2\nscipy==1.17.1\nopenpyxl==3.1.5\nlxml==6.1.2\npandas==2.3.3\n'
    blocked=private_terms()
    for k,v in items.items():
        t=v.decode('utf-8-sig')
        check_text(t,blocked,k,True)
        assert not re.search(r'(?i)([c-d]:[/\\]|greenagent\.top|data-prod|\.public-run|@(?:qq|163|gmail|bjtu)\.|sk-[A-Za-z0-9]{18,}|api_key\s*=)',t),k
    items['SHA256SUMS.txt']=''.join(hashlib.sha256(v).hexdigest()+'  '+k+'\n' for k,v in sorted(items.items())).encode()
    out=S/'replication_checked.zip'
    with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for k in sorted(items,key=lambda k:(k!='README.md',k)):
            info=zipfile.ZipInfo('replication/'+k,date_time=(2026,12,28,12,0,0))
            info.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(info,items[k])
    with tempfile.TemporaryDirectory(prefix='review_zip_',dir=S) as d:
        with zipfile.ZipFile(out) as z:
            assert z.testzip() is None
            z.extractall(d)
        loc=Path(d)/'replication'
        def execute(script,*args):
            subprocess.run([sys.executable,'-B','-X','utf8',str(loc/script),*map(str,args)],check=True,cwd=loc)
        execute('verify.py')
        if '--full' in sys.argv:
            execute('rerun_survey.py',S/'choices.xlsx')
            execute('pathcheck.py',S/'eib2019.zip')
            execute('home_check.py',S/'eib2019.zip')
            execute('mentions.py',S/'eib2019.zip')
            execute('mentions_check.py',S/'eib2019.zip')
            execute('verify.py')
    print('zip',len(items),out.stat().st_size,hashlib.sha256(out.read_bytes()).hexdigest())
    if '--stage' not in sys.argv:
        dest=O/'实验复核材料.zip'
        dest.write_bytes(out.read_bytes())
        assert dest.read_bytes()==out.read_bytes()
if __name__=='__main__':pack()

