"""Read the real references, mate offsets and interface dimensions on a 2C copy."""
from pathlib import Path
import sys

from wave2c_native import ROOT
from wave2_native import adapter, owned, save, folder_for, TOP, TRUSS1
from solver_execution_lock import solver_execution_lock

PROBE = r'''Sub main()
Dim app As Object, doc As Object, fs As Object, output As Object
Dim features As Variant, f As Object, m As Object, ent As Object, c As Object
Dim i As Long, j As Long, s As String, d As Object, a As Object, k As String
Set app=Application.SldWorks
Set doc=app.ActiveDoc
Set fs=CreateObject("Scripting.FileSystemObject")
Set output=fs.CreateTextFile("DESTINATION",True,True)
output.WriteLine "DOCUMENT" & vbTab & doc.GetPathName
On Error Resume Next
features=doc.FeatureManager.GetFeatures(False)
For i=LBound(features) To UBound(features)
Set f=features(i)
k=f.GetTypeName2
s=k & vbTab & f.Name
If Left(k,4)="Mate" And k<>"MateGroup" Then
Set m=Nothing
Set m=f.GetSpecificFeature2
If Not m Is Nothing Then
s=s & vbTab & CStr(f.IsSuppressed)
For j=0 To m.GetMateEntityCount-1
Set ent=m.MateEntity(j)
Set c=Nothing
Set c=ent.ReferenceComponent
If Not c Is Nothing Then s=s & vbTab & c.Name2
Next j
End If
End If
Set a=Nothing
Set a=f.GetFirstDisplayDimension
For j=0 To 29
If a Is Nothing Then Exit For
Set d=a.GetDimension2(0)
s=s & vbTab & d.FullName & "=" & CStr(d.SystemValue*1000)
Set a=f.GetNextDisplayDimension(a)
Next j
If InStr(s,"=")>0 Or Left(k,4)="Mate" Then output.WriteLine s
Next i
output.WriteLine "COMPLETE" & vbTab & CStr(UBound(features)+1)
output.Close
End Sub
'''


def probe(tag, name):
    root = folder_for(tag, ROOT)
    evidence = root/"placement_evidence"/("interfaces_"+name)
    if not name.isalnum() or evidence.resolve() != evidence:
        raise ValueError(name)
    with solver_execution_lock(ROOT):
        evidence.mkdir()
        g = adapter(ROOT)
        from native_feature_audit import run
        with owned(root,g) as sw:
            files = dict(top=TOP, truss=TRUSS1, connector=Path("桁架1/17-连接板20×120×180.SLDPRT"),
                         fixed=Path("门架图/固定门架/固定门架图总装配.SLDASM"),
                         moving=Path("门架图/活动门架/活动门架图总装配.SLDASM"))
            for key, part in files.items():
                path = root/part
                e,w = g.int_ref(),g.int_ref()
                doc = sw.OpenDoc6(str(path),2 if path.suffix==".SLDASM" else 1,67,"",e,w)
                if not doc or e.value or Path(g._get(doc,"GetPathName")).resolve()!=path or not g._get(doc,"IsOpenedReadOnly"):
                    raise RuntimeError((path,e.value))
                doc.Visible=True
                if path.suffix==".SLDASM":
                    g.fully_resolve(doc)
                    save(evidence/(key+".json"),{str(g._get(c,"Name2")):bool(g._get(c,"IsFixed"))
                                                  for c in doc.GetComponents(True) or []})
                lines=run(sw,doc,evidence,key,PROBE)
                print(key,len(lines),flush=True)
                sw.CloseAllDocuments(True)


if __name__=="__main__":
    probe(*sys.argv[1:])
