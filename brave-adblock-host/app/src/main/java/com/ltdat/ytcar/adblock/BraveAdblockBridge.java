package com.ltdat.ytcar.adblock;
import android.content.Context;
import android.net.Uri;
import android.util.Base64;
import android.util.Log;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import org.json.JSONObject;
import org.mlm.adblock.AdblockEngine;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class BraveAdblockBridge {
 private static final String TAG="YTCarBraveAdblock";
 private static final Object LOCK=new Object();
 private static final ExecutorService INIT=Executors.newSingleThreadExecutor(r->{Thread t=new Thread(r,"YTCar-BraveInit");t.setDaemon(true);return t;});
 private static volatile AdblockEngine engine;
 private static volatile boolean started;
 private BraveAdblockBridge(){}
 private static void ensureInit(Context c){
  if(engine!=null||started)return;
  synchronized(LOCK){if(engine!=null||started)return;started=true;Context app=c.getApplicationContext();INIT.execute(()->{
   AdblockEngine candidate=null;
   try{candidate=AdblockEngine.create();String rules=read(app,"adblock/filter-list.txt");
    if(rules.trim().isEmpty()||!candidate.loadFilterList(rules))throw new IllegalStateException("Brave filters failed");
    if(!candidate.loadResources(read(app,"adblock/resources.json")))throw new IllegalStateException("Brave resources failed");
    engine=candidate;Log.i(TAG,"Brave adblock-rust initialized asynchronously");
   }catch(Throwable e){if(candidate!=null)try{candidate.close();}catch(Throwable ignored){}Log.e(TAG,"Brave initialization failed open; Skip Ads fallback remains",e);}
  });}
 }
 public static WebResourceResponse intercept(WebView view,WebResourceRequest req){
  try{
   if(view==null||req==null||req.getUrl()==null)return null;
   ensureInit(view.getContext().getApplicationContext());
   if(req.isForMainFrame())return null;
   Uri uri=req.getUrl();String url=uri.toString();
   if(!url.startsWith("http://")&&!url.startsWith("https://"))return null;
   if(host(uri.getHost(),"googlevideo.com"))return null;
   AdblockEngine e=engine;if(e==null)return null;
   String source=view.getUrl();if(source==null||(!source.startsWith("http://")&&!source.startsWith("https://")))source=url;
   String accept=null;for(Map.Entry<String,String> h:req.getRequestHeaders().entrySet())if("accept".equalsIgnoreCase(h.getKey())){accept=h.getValue();break;}
   AdblockEngine.Decision d=e.check(url,source,requestType(uri,accept));
   String rewritten=d.rewritten;if(rewritten!=null&&!rewritten.isEmpty()&&!rewritten.equals(url))return redirect(rewritten);
   if(d.redirect!=null&&!d.redirect.isEmpty()){WebResourceResponse data=data(d.redirect);if(data!=null)return data;if(d.redirect.startsWith("http://")||d.redirect.startsWith("https://"))return redirect(d.redirect);}
   return d.matched?empty():null;
  }catch(Throwable ex){Log.w(TAG,"Request filter failed open",ex);return null;}
 }
 public static void injectCosmetics(WebView view,String page){
  try{
   if(view==null||page==null||!youtube(Uri.parse(page).getHost()))return;
   ensureInit(view.getContext().getApplicationContext());AdblockEngine e=engine;if(e==null)return;
   AdblockEngine.Cosmetics c=e.cosmetics(page);if(c==null)return;
   String css=c.css,js=c.js;if(css==null)css="";if(js==null)js="";
   if(css.getBytes(StandardCharsets.UTF_8).length>262144||js.getBytes(StandardCharsets.UTF_8).length>262144)return;
   if(css.isEmpty()&&js.isEmpty())return;
   StringBuilder code=new StringBuilder("(function(){try{");
   if(!css.isEmpty())code.append("var id='ytcar-brave-adblock-style';var s=document.getElementById(id);if(!s){s=document.createElement('style');s.id=id;(document.head||document.documentElement).appendChild(s);}s.textContent=").append(JSONObject.quote(css)).append(";");
   if(!js.isEmpty())code.append("\n").append(js).append("\n");
   code.append("}catch(e){}})();");view.evaluateJavascript(code.toString(),null);
  }catch(Throwable ex){Log.w(TAG,"Cosmetic injection failed open",ex);}
 }
 private static boolean youtube(String h){return host(h,"youtube.com")||host(h,"youtube-nocookie.com");}
 private static boolean host(String h,String d){return h!=null&&(h.equalsIgnoreCase(d)||h.toLowerCase(java.util.Locale.ROOT).endsWith("."+d));}
 private static String requestType(Uri u,String a){
  String t=a==null?"":a.toLowerCase(java.util.Locale.ROOT);
  if(t.contains("javascript"))return "script";if(t.contains("text/css"))return "stylesheet";if(t.contains("image/"))return "image";
  if(t.contains("video/")||t.contains("audio/"))return "media";if(t.contains("json")||t.contains("xml"))return "xmlhttprequest";
  String p=u.getLastPathSegment()==null?"":u.getLastPathSegment().toLowerCase(java.util.Locale.ROOT);
  if(p.endsWith(".js"))return "script";if(p.endsWith(".css"))return "stylesheet";if(p.matches(".*\\.(png|jpg|jpeg|gif|webp|svg|avif)$"))return "image";
  if(p.matches(".*\\.(mp4|webm|m3u8|mp3|ogg|wav|m4a)$"))return "media";return "other";
 }
 private static String read(Context c,String name)throws Exception{
  try(InputStream in=c.getAssets().open(name);ByteArrayOutputStream out=new ByteArrayOutputStream()){
   byte[] b=new byte[32768];int n;while((n=in.read(b))!=-1)out.write(b,0,n);return out.toString(StandardCharsets.UTF_8.name());
  }
 }
 private static WebResourceResponse empty(){return new WebResourceResponse("text/plain","UTF-8",new ByteArrayInputStream(new byte[0]));}
 private static WebResourceResponse redirect(String u){Map<String,String> h=new HashMap<>();h.put("Location",u);h.put("Cache-Control","no-store");return new WebResourceResponse("text/plain","UTF-8",307,"Temporary Redirect",h,new ByteArrayInputStream(new byte[0]));}
 private static WebResourceResponse data(String u){
  if(u==null||!u.startsWith("data:"))return null;int comma=u.indexOf(',');if(comma<0)return null;
  try{String[] m=u.substring(5,comma).split(";");String mime=m.length>0&&m[0].contains("/")?m[0]:"text/plain";String cs="UTF-8";boolean b64=false;
   for(String x:m){if(x.regionMatches(true,0,"charset=",0,8))cs=x.substring(8);if("base64".equalsIgnoreCase(x))b64=true;}
   byte[] bytes=b64?Base64.decode(u.substring(comma+1),Base64.DEFAULT):Uri.decode(u.substring(comma+1)).getBytes(Charset.forName(cs));
   return new WebResourceResponse(mime,cs,new ByteArrayInputStream(bytes));
  }catch(Throwable e){Log.w(TAG,"Bad data redirect",e);return null;}
 }
}
