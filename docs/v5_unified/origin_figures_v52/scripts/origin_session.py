"""Use one private, hidden Origin automation session, with mandatory exit and independent PID checks."""
from pathlib import Path
import importlib,importlib.metadata,sys,os,time,traceback,subprocess,platform
from guard import OUT,ROOT,WORK,AUDIT,origins,jwrite,load
def validate_env():
    drive=ROOT.anchor
    assert drive[:1].upper()=='E'
    assert Path(os.environ['UV_CACHE_DIR']).resolve()==Path(drive,'Cache','uv').resolve()
    for var in ('TMP','TEMP'):
        assert Path(os.environ[var]).resolve().is_relative_to(OUT)
    assert not sys.flags.optimize and sys.dont_write_bytecode
    return {k:importlib.metadata.version(k) for k in ('originpro','openpyxl','pandas','numpy')}
def run():
    versions=validate_env()
    earlier=origins()
    if earlier['active_entries']:
        raise RuntimeError('Existing Origin user session detected. No attachment attempted.')
    assert not load(AUDIT/'input_guard.json')['process_baseline']['active_entries']
    print('Origin preflight',earlier['active_entries'],'versions',versions,flush=True)
    review='--review' in sys.argv
    request=WORK/'review.request'
    assert not request.exists()
    import originpro as op
    pid=None
    events=[]
    success=False
    try:
        op.set_show(False)
        version=op.lt_float('@V')
        during=origins()
        assert 10.1<=version<10.2 and during['active_entries']==1
        pid=during['active_pids'][0]
        print('Private Origin 2024 PID',pid,'internal version',version,flush=True)
        while True:
            try:
                import origin_pages
                if events:
                    for key in ['evidence','panels','origin_pages']:
                        importlib.reload(sys.modules[key])
                assert origins()['active_pids']==[pid]
                origin_pages.main(earlier,pid)
                success=True
                events.append('saved_and_read_back')
            except Exception as error:
                success=False
                traceback.print_exc()
                events.append(type(error).__name__)
                if not review:raise
            if not review:break
            print('Bounded private QA window. Waiting for finish or rebuild in the SAME session.',flush=True)
            end=time.monotonic()+1200
            while time.monotonic()<end and not request.is_file():time.sleep(.45)
            if not request.is_file():break
            msg=request.read_text('utf-8-sig').strip()
            request.unlink()
            if msg=='finish':break
            if msg!='rebuild':raise ValueError('Invalid QA instruction')
        assert success
    finally:
        op.exit()
        print('op.exit() returned',flush=True)
        jwrite(WORK/'origin_exit.json',dict(before=earlier,live_pid=pid,op_exit_returned=True,saved_and_reopened=success,
            session_events=events,packages=versions,python=platform.python_version(),process_temp_on_project_drive=True,uv_cache_on_project_drive=True))
def receipt():
    log=load(WORK/'origin_exit.json')
    assert log['op_exit_returned'] and log['saved_and_reopened']
    after=origins()
    prior={p['pid'] for p in log['before']['processes']}
    assert log['live_pid']==load(AUDIT/'origin_project.json')['live_pid']
    assert not (set(after['active_pids'])-prior)
    log.update(after=after,new_active_pids=[],build_pid_active=log['live_pid'] in after['active_pids'],
        new_system_entries=[r['pid'] for r in after['processes'] if r['pid'] not in prior])
    jwrite(AUDIT/'origin_exit.json',log)
    print('New active Origin processes:',len(log['new_active_pids']),'system entries:',after['total_entries'])
if __name__=='__main__':
    if '--receipt' in sys.argv:receipt()
    else:run()

