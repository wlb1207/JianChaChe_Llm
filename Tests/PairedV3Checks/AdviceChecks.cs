using System.IO;
using System.Net;
using System.Net.Http;
using System.Reflection;
using System.Text;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using LlmWpfPrototype;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;

internal static partial class Probe
{
    // No sockets or real service configuration. Test the actual stream decoder and UI.
    private sealed class ResponseStub:HttpMessageHandler
    {
        internal string ExpectedModel = string.Empty;
        internal string? Next;
        internal readonly List<(string System,string Body)> Received=[];
        internal string LastRequest = string.Empty;
        internal string LastError = string.Empty;
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage req,CancellationToken ct)
        {
            LastRequest=req.RequestUri?.ToString()??string.Empty;
            try
            {
                if(req.Headers.Authorization!=null || req.RequestUri?.Host!="design.invalid" || req.Method!=HttpMethod.Post)
                    throw new InvalidOperationException("Unexpected request.");
                using var json=JsonDocument.Parse(await req.Content!.ReadAsStringAsync(ct));
                var root=json.RootElement;
                var messages=root.GetProperty("messages");
                if(messages.GetArrayLength()!=2 || messages[0].GetProperty("role").GetString()!="system" ||
                    messages[1].GetProperty("role").GetString()!="user" || root.GetProperty("model").GetString()!=ExpectedModel)
                    throw new InvalidOperationException("Unexpected messages.");
                var stream=root.TryGetProperty("stream",out var streamValue) && streamValue.ValueKind==JsonValueKind.True;
                Received.Add((messages[0].GetProperty("content").GetString()!,messages[1].GetProperty("content").GetString()!));
                await Task.Delay(40,ct);
                if(Next==null)return new HttpResponseMessage(HttpStatusCode.BadGateway){Content=new StringContent("DO-NOT-PRINT")};
                string Event(string s)=>"data: "+JsonSerializer.Serialize(new{choices=new[]{new{delta=new{content=s}}}})+"\n\n";
                if(stream)
                    return new HttpResponseMessage(HttpStatusCode.OK){Content=new StringContent(
                        Event(Next[..4])+Event(Next[4..])+"data: [DONE]\n\n",Encoding.UTF8,"text/event-stream")};
                return new HttpResponseMessage(HttpStatusCode.OK){Content=new StringContent(
                    JsonSerializer.Serialize(new{choices=new[]{new{message=new{content=Next}}}}),
                    Encoding.UTF8,"application/json")};
            }
            catch(Exception ex)
            {
                LastError=ex.GetType().Name+":"+ex.Message;
                throw;
            }
        }
    }

    private static async Task<(string Data,string Prompt)> ReadDialog(Window win,bool available,bool submit,
        string? capture=null,Action? during=null)
    {
        var button=Field<Button>(win,"PairedPreviewAdvice");
        var summary=Field<TextBlock>(win,"PairedAdviceSummary").Text;
        Require(button.IsEnabled,"advice.can.preview."+summary);
        var tcs=new TaskCompletionSource<(string,string)>(TaskCreationOptions.RunContinuationsAsynchronously);
        _=win.Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
            Window? popup=null;
            try{
                popup=win.OwnedWindows.Cast<Window>().Single(w=>w.Name=="PairedConsent");
                popup.UpdateLayout();
                var confirm=Field<Button>(popup,"PairedSend");
                Require(confirm.IsEnabled==available&&popup.Opacity==0,"advice.permission."+available);
                if(capture!=null)Capture(popup,capture);
                var tab=Find<TabControl>(popup,"")!;
                tab.SelectedIndex=1;
                popup.UpdateLayout();
                string nums=Field<TextBox>(popup,"PairedNumbers").Text;
                tab.SelectedIndex=2;
                popup.UpdateLayout();
                string sys=Field<TextBox>(popup,"PairedInstructions").Text;
                during?.Invoke();
                Press(submit?confirm:Field<Button>(popup,"PairedCancel"));
                tcs.TrySetResult((nums,sys));
            }catch(Exception ex){
                popup?.Close();
                tcs.TrySetException(ex);
            }
        }));
        Press(button);
        return await tcs.Task;
    }

    private static async Task CheckOfflinePreview(Window win,int candidates,int feedback,bool capture,double? measured=null)
    {
        var tabs=Field<TabControl>(win,"Details");
        var original=tabs.SelectedIndex;
        tabs.SelectedIndex=5;
        win.UpdateLayout();
        var kind=Field<ComboBox>(win,"PairedAdviceType");
        kind.SelectedIndex=feedback;
        if(capture)Capture(win,"07_advice");
        var (data,prompt)=await ReadDialog(win,false,false,capture?"08_preview":null);
        var payload=ChatGptVehicleChoice.Read(Encoding.UTF8.GetBytes(data));
        Require(payload.candidates.Length==candidates && payload.results.Length==feedback &&
            !data.Contains(@":\") && !data.Contains("16440m") && !prompt.Contains(@":\") &&
            !prompt.Contains("302 号") && !data.Contains("本地") && prompt.Contains("本轮范围"),
            "advice.numeric.only."+candidates);
        if(measured!=null)
            Require(Math.Abs(payload.results[0][2]-measured.Value)<.00002 && payload.results[0][0]==7 &&
                payload.results[0][6]==3 && payload.results[0][7]==100 && prompt.Contains("本次复算")&&prompt.Contains("150 mm"),
                "advice.uses.new.302.result");
        if(feedback==0)Require(payload.brief[11]==200,"advice.initial.wind");
        if(candidates==12){
            kind.SelectedIndex=2;
            Require(!Field<Button>(win,"PairedPreviewAdvice").IsEnabled,"advice.no.single.vehicle.comparison");
            kind.SelectedIndex=feedback;
        }
        Require(!Field<Button>(win,"PairedAdopt").IsEnabled,"advice.no.auto.adopt");
        tabs.SelectedIndex=original;
        win.UpdateLayout();
    }

    private static async Task<int> CheckAdviceWithStub(string model)
    {
        var cfg=new LlmOptions{Mode="Local",Provider="OpenAI",ApiBaseUrl="https://design.invalid/v1",Model=model,
            ApiKeyEnvName="__PAIRED_V3_TEST_NO_KEY__"};
        using var service=new LlmService(cfg,new ParameterDictionaryService(new TrussChordSectionConfigService()));
        var stub=new ResponseStub();
        stub.ExpectedModel=model;
        using var client=new HttpClient(stub);
        // Pin both transports before allowing a test click. The UI does not include a test mode.
        foreach(string name in new[]{"_localKnowledgeHttpClient","_httpClient"}){
            var field=typeof(LlmService).GetField(name,BindingFlags.NonPublic|BindingFlags.Instance)!;
            ((HttpClient)field.GetValue(service)!).Dispose();
            field.SetValue(service,client);
            Require(ReferenceEquals(field.GetValue(service),client),"transport.stub."+name);
        }
        var trace=new List<string>();service.DiagnosticLogEmitted+=msg=>trace.Add(msg);
        var lab=new SectionLabWindow(service);
        lab.Show();
        await Wait(()=>Find<Button>(lab,"OpenPairedEvidence") is {IsVisible:true} &&
            ((Button)lab.FindName("SolveBtn")).IsEnabled,"stub.host.ready");
        Press(Field<Button>(lab,"OpenPairedEvidence"));
        var win=lab.OwnedWindows[0];
        await Wait(()=>Find<TabControl>(win,"Details")!=null,"stub.workbench");
        var tabs=Field<TabControl>(win,"Details");
        tabs.SelectedIndex=5;win.UpdateLayout();
        var choices=Field<ComboBox>(win,"PairedVariants");
        var range=Field<CheckBox>(win,"PairedKnownOnly");
        var kind=Field<ComboBox>(win,"PairedAdviceType");
        var goal=Field<ComboBox>(win,"PairedGoal");
        var accept=Field<Button>(win,"PairedAdopt");
        var response=Field<TextBlock>(win,"PairedAnswer");
        var before=choices.SelectedIndex;
        range.IsChecked=true;
        var (preview,_)=await ReadDialog(win,true,false);
        Require(stub.Received.Count==0&&ChatGptVehicleChoice.Read(Encoding.UTF8.GetBytes(preview)).candidates.Length==6,
            "stub.cancel.no.request");
        foreach(var invalid in new[]{" ","bad model!","bad\nmodel"})
        {
            cfg.Model=invalid;
            await ReadDialog(win,false,false);
        }
        cfg.Model=model;
        await ReadDialog(win,true,true,during:()=>cfg.Model="gpt-changed");
        Require(stub.Received.Count==0&&!accept.IsEnabled&&choices.SelectedIndex==before,"stub.route.changed");
        cfg.Model=model;
        async Task Submit(string? raw,bool ok,string name){
            int calls=stub.Received.Count;
            stub.Next=raw;
            var (data,instructions)=await ReadDialog(win,true,true);
            try
            {
                await Wait(()=>stub.Received.Count==calls+1 &&
                    !response.Text.Contains("\u7B49\u5F85\u672C\u6B21\u6A21\u578B\u56DE\u590D",StringComparison.Ordinal),"stub.return."+name);
            }
            catch(Exception ex)
            {
                throw new InvalidOperationException($"stub.return.{name}; calls={stub.Received.Count}; answer={response.Text}; request={stub.LastRequest}; handler={stub.LastError}",ex);
            }
            Require(stub.Received.Count==calls+1&&stub.Received[^1]==(instructions,data)&&
                accept.IsEnabled==ok&&response.Text.Contains(ok?model:"未获得"),"stub.validate."+name);
        }
        string Reply(int id,int state,int action,int prediction=0)=>JsonSerializer.Serialize(
            new VehicleAnswer(id,0,state,action,prediction,"仅作为界面回归的模拟建议。"));
        await Submit(null,false,"http.failure");
        Require(!trace.Any(x=>x.Contains("DO-NOT-PRINT")),"stub.no.error.body");
        await Submit("null",false,"malformed");
        await Submit(Reply(16,1,2,3),false,"wrong.state");
        await Submit(Reply(16,4,1,3),false,"wrong.direction");
        await Submit(Reply(91,4,2,3),false,"unknown.id");
        await Submit(Reply(3,4,4),false,"already.measured");
        await Submit(Reply(16,4,2,3),true,"shrink");
        Require(choices.SelectedIndex==before&&response.Text.Contains("超限"),"stub.confirm.before.switch");
        goal.SelectedIndex=1;
        Require(!accept.IsEnabled,"stub.clear.after.goal");
        goal.SelectedIndex=0;
        kind.SelectedIndex=2;
        await Submit(Reply(3,4,6),false,"wrong.final");
        await Submit(Reply(4,4,6),true,"lightest.final");
        Press(accept);
        Require(choices.Text.StartsWith("4 号")&&tabs.SelectedIndex==0,"stub.apply.result");
        var undo=Field<Button>(win,"PairedUndo");
        Press(undo);
        Require(choices.SelectedIndex==before,"stub.undo");
        tabs.SelectedIndex=5;win.UpdateLayout();
        kind.SelectedIndex=0;
        await Submit(Reply(16,0,0),true,"initial");
        Field<ComboBox>(win,"PairedEndMode").SelectedIndex=1;
        kind.SelectedIndex=1;
        Require(!accept.IsEnabled,"stub.invalidate.scope");
        win.Close();
        lab.Close();
        return stub.Received.Count;
    }
}
