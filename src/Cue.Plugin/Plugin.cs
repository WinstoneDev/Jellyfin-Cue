using MediaBrowser.Controller.Net;
using MediaBrowser.Common.Configuration;
using MediaBrowser.Common.Plugins;
using MediaBrowser.Controller;
using MediaBrowser.Controller.Plugins;
using MediaBrowser.Controller.Library;
using MediaBrowser.Controller.Entities;
using MediaBrowser.Controller.Entities.TV;
using MediaBrowser.Controller.Session;
using MediaBrowser.Model.Plugins;
using MediaBrowser.Model.Serialization;
using MediaBrowser.Model.Tasks;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using System.Diagnostics;
using System.Text.Json;

namespace CuePreview;
public sealed class Plugin(IApplicationPaths paths, IXmlSerializer xml)
    : BasePlugin<BasePluginConfiguration>(paths,xml), IHasWebPages {
    public override string Name => "Cue Preview";
    public override Guid Id => new("159afcb2-4564-4a21-98e9-9de7a299bea2");
    public override string Description => "Private episode review. No playback actions.";
    public IEnumerable<PluginPageInfo> GetPages(){
        yield return new(){Name="CuePreview",EmbeddedResourcePath="CuePreview.admin.html"};
    }
}
public sealed class Registration : IPluginServiceRegistrator {
    public void RegisterServices(IServiceCollection services, IServerApplicationHost host){
        services.AddSingleton<QueueService>();
        services.AddHostedService(sp=>sp.GetRequiredService<QueueService>());
    }
}
public sealed class QueueService(IApplicationPaths paths, ILibraryManager library, ISessionManager sessions):BackgroundService {
    readonly SemaphoreSlim scan=new(1);
    CancellationTokenSource? active;
    public string Status="Idle";
    public void StopJob()=>Volatile.Read(ref active)?.Cancel();
    public string[] Libraries()=>library.GetVirtualFolders().Select(x=>x.Name).ToArray();
    public async Task<string> Call(object request,CancellationToken token){
        var python=Environment.GetEnvironmentVariable("CUE_PYTHON");
        var script=Environment.GetEnvironmentVariable("CUE_WORKER");
        if(!File.Exists(python)||!File.Exists(script))throw new IOException();
        var info=new ProcessStartInfo(python){UseShellExecute=false,CreateNoWindow=true,
            RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardInputEncoding=new System.Text.UTF8Encoding(false)};
        info.ArgumentList.Add("-E");info.ArgumentList.Add(script);
        info.ArgumentList.Add(Path.Combine(paths.DataPath,"CuePreview"));
        using var p=Process.Start(info)!;
        using var kill=token.Register(()=>{try{p.Kill(true);}catch(InvalidOperationException){}});
        try{p.PriorityClass=ProcessPriorityClass.BelowNormal;}catch{}
        var output=p.StandardOutput.ReadToEndAsync();
        var errors=p.StandardError.ReadToEndAsync();
        await p.StandardInput.WriteLineAsync(JsonSerializer.Serialize(request));
        p.StandardInput.Close();
        await p.WaitForExitAsync(token);
        await errors;
        if(p.ExitCode!=0)throw new IOException();
        return await output;
    }
    public async Task Inventory(CancellationToken token){
        if(!await scan.WaitAsync(0,token))return;
        try{
            var rows=new List<object>();
            foreach(var e in library.GetItemList(new InternalItemsQuery{IncludeItemTypes=[Jellyfin.Data.Enums.BaseItemKind.Episode]}).OfType<Episode>()){
                token.ThrowIfCancellationRequested();
                var folder=library.GetCollectionFolders(e).FirstOrDefault()?.Name;
                if(folder==null)continue;
                foreach(var m in ((IHasMediaSources)e).GetMediaSources(false)){
                    if(string.IsNullOrEmpty(m.Path)||!Path.IsPathFullyQualified(m.Path))continue;
                    rows.Add(new{folder,item=e.Id.ToString("N"),source=m.Id,path=m.Path,series=e.SeriesName,
                        group=e.SeriesId.ToString("N"),season=e.ParentIndexNumber,number=e.IndexNumber,title=e.Name});
                }
            }
            await Call(new{op="inventory",rows},token);
        }finally{scan.Release();}
    }
    protected override async Task ExecuteAsync(CancellationToken stoppingToken){
        var next=DateTime.MinValue;
        while(!stoppingToken.IsCancellationRequested){
            await Task.Delay(10000,stoppingToken);
            try{
                if(sessions.Sessions.Any(s=>s.NowPlayingItem!=null)){Status="Playback";continue;}
                if(DateTime.UtcNow>=next){
                    await Inventory(stoppingToken);
                    next=DateTime.UtcNow.AddMinutes(30);
                }
                using var job=CancellationTokenSource.CreateLinkedTokenSource(stoppingToken);
                job.CancelAfter(TimeSpan.FromHours(2));
                Interlocked.Exchange(ref active,job);
                Status="Checking";
                try{
                    var task=Call(new{op="tick"},job.Token);
                    while(!task.IsCompleted){
                        await Task.WhenAny(task,Task.Delay(3000,job.Token));
                        if(sessions.Sessions.Any(s=>s.NowPlayingItem!=null)||job.IsCancellationRequested){job.Cancel();break;}
                    }
                    Status=JsonSerializer.Deserialize<string>(await task)??"Idle";
                }finally{Interlocked.Exchange(ref active,null);}
            }catch(OperationCanceledException){Status="Interrupted";}
            catch(Exception){Status="Check worker / storage";}
        }
    }
}
public sealed class Scan(QueueService queue):IScheduledTask {
    public string Name=>"Cue Preview";
    public string Description=>"Reconcile the selected episode libraries";
    public string Key=>"CuePreviewInventory";
    public string Category=>"Cue";
    public IEnumerable<TaskTriggerInfo> GetDefaultTriggers()=>[];
    public async Task ExecuteAsync(IProgress<double> progress,CancellationToken token){
        await queue.Inventory(token);progress.Report(100);
    }
}
[ApiController,Route("CuePreview"),Authorize(Policy="RequiresElevation")]
[ResponseCache(NoStore=true)]
public sealed class AdminController(QueueService queue):ControllerBase {
    [HttpPost("admin")]
    public async Task<IActionResult> Action([FromBody] JsonElement body,CancellationToken token){
        if(!body.TryGetProperty("op",out var verb) || verb.GetString() is not ("study" or "list" or "scan" or "settings" or "pause" or "resume" or "cancel" or "review" or "retry"))return BadRequest();
        try{
            if(verb.GetString()=="scan")await queue.Inventory(token);
            var result=await queue.Call(body,token);
            if(verb.GetString() is "pause" or "cancel" or "settings")queue.StopJob();
            return Content(JsonSerializer.Serialize(new{data=JsonSerializer.Deserialize<JsonElement>(result),
                status=queue.Status,libraries=queue.Libraries()}),"application/json");
        }catch(Exception){return StatusCode(503,"Cue worker unavailable. Check Python, worker and data permissions.");}
    }
}

