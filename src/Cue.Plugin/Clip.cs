using System.Diagnostics;
using MediaBrowser.Controller.Library;
using MediaBrowser.Controller.Entities;
using MediaBrowser.Controller.Entities.TV;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace CuePreview;
[ApiController,Route("CuePreview/clip"),Authorize(Policy="RequiresElevation"),ResponseCache(NoStore=true)]
public sealed class ClipController(ILibraryManager library):ControllerBase {
    static readonly SemaphoreSlim capacity=new(1);
    [HttpGet("{id}")]
    public async Task<IActionResult> Clip(Guid id,[FromQuery]string source,[FromQuery]int start,CancellationToken token){
        if(start<0||library.GetItemById(id) is not Episode ep)return BadRequest();
        var path=((IHasMediaSources)ep).GetMediaSources(false).FirstOrDefault(m=>m.Id==source)?.Path;
        if(path==null||!Path.IsPathFullyQualified(path)||!System.IO.File.Exists(path)||
           !new[]{".mp4",".mkv",".mov",".avi",".m4v",".ts",".webm"}.Contains(Path.GetExtension(path).ToLowerInvariant()))return NotFound();
        if(!await capacity.WaitAsync(0,token))return StatusCode(429);
        try{
            using var timeout=CancellationTokenSource.CreateLinkedTokenSource(token);
            timeout.CancelAfter(TimeSpan.FromSeconds(90));
            var psi=new ProcessStartInfo(Environment.GetEnvironmentVariable("CUE_FFMPEG")??"/usr/lib/jellyfin-ffmpeg/ffmpeg"){
                UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true};
            foreach(var arg in new[]{"-nostdin","-v","error","-threads","2","-protocol_whitelist","file,pipe","-ss",start.ToString(),"-i",path,
                "-t","30","-map","0:V:0","-map","0:a:0?","-vf","scale=854:480:force_original_aspect_ratio=decrease:force_divisible_by=2",
                "-c:v","libx264","-preset","veryfast","-threads","2","-pix_fmt","yuv420p","-maxrate","1800k","-bufsize","3500k",
                "-c:a","aac","-ac","2","-movflags","frag_keyframe+empty_moov","-f","mp4","pipe:1"})psi.ArgumentList.Add(arg);
            using var process=Process.Start(psi)!;
            try{
                var err=process.StandardError.ReadToEndAsync();
                using var buf=new MemoryStream();
                await process.StandardOutput.BaseStream.CopyToAsync(buf,timeout.Token);
                await process.WaitForExitAsync(timeout.Token);
                await err;
                if(process.ExitCode!=0||buf.Length==0)return StatusCode(422);
                return File(buf.ToArray(),"video/mp4");
            }finally{if(!process.HasExited)process.Kill(true);}
        }finally{capacity.Release();}
    }
}
