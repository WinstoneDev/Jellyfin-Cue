using MediaBrowser.Controller.Library;
using MediaBrowser.Controller.Net;
using MediaBrowser.Controller.Entities;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using System.Text.Json;

namespace CuePreview;
public record Vote(Guid Item,string Id,int Revision,int Index,string Role,string Rating,double Start,double End,bool Research);
[ApiController,Route("CuePreview/feedback"),Authorize,ResponseCache(NoStore=true)]
public sealed class FeedbackController(QueueService queue,ILibraryManager library,IAuthorizationContext auth):ControllerBase {
    [HttpGet("/CuePreview/player.js"),AllowAnonymous]
    public IActionResult Player()=>File(typeof(Plugin).Assembly.GetManifestResourceStream("CuePreview.player.js")!,"text/javascript");
    [HttpGet("/CuePreview/marks/{id}")]
    public async Task<IActionResult> Marks(Guid id,CancellationToken token){
        var user=(await auth.GetAuthorizationInfo(HttpContext)).User;
        if(user==null||library.GetItemById(id) is not MediaBrowser.Controller.Entities.TV.Episode ep||
           !ep.IsVisible(user)||((IHasMediaSources)ep).GetMediaSources(false).Count()!=1)return NotFound();
        return Content(await queue.Call(new{op="marks",item=id.ToString("N")},token),"application/json");
    }
    [HttpGet("page"),AllowAnonymous]
    public IActionResult PageHtml(){
        using var r=new StreamReader(typeof(Plugin).Assembly.GetManifestResourceStream("CuePreview.feedback.html")!);
        return Content(r.ReadToEnd(),"text/html");
    }
    [HttpGet]
    public async Task<IActionResult> List(CancellationToken token){
        var user=(await auth.GetAuthorizationInfo(HttpContext)).User;
        if(user==null)return Unauthorized();
        var allowed=library.GetItemList(new InternalItemsQuery(user){IncludeItemTypes=[Jellyfin.Data.Enums.BaseItemKind.Episode]})
            .Where(e=>e.IsVisible(user)).Select(e=>e.Id.ToString("N")).ToArray();
        return Content(await queue.Call(new{op="visible",allowed},token),"application/json");
    }
    [HttpPost]
    public async Task<IActionResult> Submit([FromBody]Vote v,CancellationToken token){
        var user=(await auth.GetAuthorizationInfo(HttpContext)).User;
        if(user==null||library.GetItemById(v.Item)?.IsVisible(user)!=true)return NotFound();
        var result=await queue.Call(new{op="feedback",actor=user.Id,item=v.Item.ToString("N"),id=v.Id,
            revision=v.Revision,index=v.Index,role=v.Role,rating=v.Rating,start=v.Start,end=v.End,research=v.Research},token);
        return Content(result,"application/json");
    }
}
