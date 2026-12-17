"""Start an independent SOLIDWORKS instance and check its COM identity before use."""
import time,subprocess,re
from pathlib import Path

def new_application(previous):
    import pythoncom,win32com.client,win32process
    def prop(a,n):
        x=getattr(a,n)
        return x() if callable(x) else x
    exe=Path(r'D:\sw\SOLIDWORKS\sldworks.exe')
    if exe.is_file():
        si=subprocess.STARTUPINFO()
        si.dwFlags|=subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow=0
        process=subprocess.Popen([str(exe),'/r','/b'],startupinfo=si,cwd=str(exe.parent))
        print('START_PRIVATE',process.pid,flush=True)
        start=time.monotonic()
        while time.monotonic()-start<120. and process.poll() is None:
            pythoncom.PumpWaitingMessages()
            try:
                rot=pythoncom.GetRunningObjectTable();ctx=pythoncom.CreateBindCtx(0)
                for moniker in rot.EnumRunning():
                    try:
                        name=moniker.GetDisplayName(ctx,None)
                        if re.fullmatch(r'!?solidworks_pid_'+str(process.pid),name,re.I):
                            instance=win32com.client.Dispatch(rot.GetObject(moniker).QueryInterface(pythoncom.IID_IDispatch))
                            if prop(instance,'GetProcessID')==process.pid and prop(instance,'GetDocumentCount')==0:
                                return instance
                    except Exception:continue
            except Exception:pass
            time.sleep(.8)
        if process.poll() is None:
            try:process.terminate()
            except Exception:pass
        raise RuntimeError('未取得独立空白 SolidWorks 实例，保留已有会话')
    app=win32com.client.DispatchEx('SldWorks.Application')
    if prop(app,'GetProcessID') not in previous:
        return app
    del app
    raise RuntimeError('已有会话，无法建立独立的 SolidWorks 进程')
