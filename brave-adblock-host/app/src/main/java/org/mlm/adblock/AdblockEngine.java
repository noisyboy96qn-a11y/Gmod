package org.mlm.adblock;
import android.util.Log;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;

/** Java-only facade for the JNI exports of Brave adblock-rust. */
public final class AdblockEngine implements AutoCloseable {
 private static final String TAG="YTCarBraveNative";private volatile long ptr;private volatile boolean closed;
 static{System.loadLibrary("adblock_ffi");}
 private AdblockEngine(long p){if(p==0)throw new IllegalStateException("Native engine returned null");ptr=p;}
 public static AdblockEngine create(){return new AdblockEngine(nativeCreate());}
 private static native long nativeCreate();
 private static native void nativeDestroy(long p);
 private static native boolean nativeLoadFilterList(long p,String s);
 private static native boolean nativeLoadResources(long p,String s);
 private static native String nativeGetCosmeticResources(long p,String u);
 private static native String nativeCheckNetworkUrls(long p,String u,String s,String t,String m);
 private static native byte[] nativeSerialize(long p);
 private static native boolean nativeDeserialize(long p,byte[] data);
 public synchronized boolean loadFilterList(String s){open();return nativeLoadFilterList(ptr,s);}
 public synchronized boolean loadResources(String s){open();return nativeLoadResources(ptr,s);}
 public Decision check(String u,String s,String t,String method){
  if(closed||ptr==0)return Decision.allow();
  try{String j=nativeCheckNetworkUrls(ptr,u,s,t,method==null?"GET":method);if(j==null||j.isEmpty())return Decision.allow();JSONObject o=new JSONObject(j);
   return new Decision(o.optBoolean("matched"),o.isNull("redirect")?null:o.optString("redirect"),o.isNull("rewritten_url")?null:o.optString("rewritten_url"),o.optBoolean("important"),o.optBoolean("exception"));
  }catch(Throwable x){Log.w(TAG,"Network check failed open",x);return Decision.allow();}
 }
 public Cosmetics cosmetics(String u){
  if(closed||ptr==0)return null;
  try{String j=nativeGetCosmeticResources(ptr,u);if(j==null||j.isEmpty())return null;JSONObject o=new JSONObject(j);JSONArray a=o.optJSONArray("selectors");StringBuilder css=new StringBuilder();
   if(a!=null)for(int i=0;i<Math.min(a.length(),5000);i++){String s=a.optString(i,"");if(!s.isEmpty()){if(css.length()>0)css.append('\n');css.append(s).append(" { display: none !important; }");}}
   return new Cosmetics(css.toString(),o.optString("js",""));
  }catch(Throwable x){Log.w(TAG,"Cosmetic check failed",x);return null;}
 }
 public synchronized boolean serializeTo(File target){
  try{
   open();
   byte[] data=nativeSerialize(ptr);
   if(data==null||data.length==0)return false;
   File parent=target.getParentFile();
   if(parent!=null&&!parent.exists()&&!parent.mkdirs())return false;
   File temp=new File(target.getAbsolutePath()+".tmp");
   try(FileOutputStream out=new FileOutputStream(temp)){
    out.write(data);out.flush();out.getFD().sync();
   }
   if(target.exists()&&!target.delete()){temp.delete();return false;}
   boolean renamed=temp.renameTo(target);
   if(!renamed)temp.delete();
   return renamed;
  }catch(Throwable error){Log.w(TAG,"Engine serialize failed",error);return false;}
 }
 public synchronized boolean deserializeFrom(File source){
  try{
   open();
   if(source==null||!source.isFile()||source.length()<=0||source.length()>64L*1024L*1024L)return false;
   byte[] data=new byte[(int)source.length()];
   try(FileInputStream in=new FileInputStream(source)){
    int offset=0;
    while(offset<data.length){
     int count=in.read(data,offset,data.length-offset);
     if(count<0)return false;
     offset+=count;
    }
   }
   return nativeDeserialize(ptr,data);
  }catch(Throwable error){Log.w(TAG,"Engine deserialize failed",error);return false;}
 }
 private void open(){if(closed||ptr==0)throw new IllegalStateException("Engine closed");}
 public synchronized void close(){if(!closed&&ptr!=0){nativeDestroy(ptr);ptr=0;closed=true;}}
 public static final class Decision{
  public final boolean matched,important,exception;public final String redirect,rewritten;
  Decision(boolean m,String r,String w,boolean i,boolean x){matched=m;redirect=r;rewritten=w;important=i;exception=x;}
  static Decision allow(){return new Decision(false,null,null,false,false);}
 }
 public static final class Cosmetics{
  public final String css,js;Cosmetics(String c,String j){css=c;js=j;}
 }
}
