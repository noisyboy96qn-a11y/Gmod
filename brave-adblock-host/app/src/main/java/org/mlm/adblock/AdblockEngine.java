package org.mlm.adblock;
import android.util.Log;
import org.json.JSONArray;
import org.json.JSONObject;
import java.util.ArrayList;

/** Java-only facade for the JNI exports of Brave adblock-rust. */
public final class AdblockEngine implements AutoCloseable {
 private static final String TAG="YTCarBraveNative";private long ptr;private boolean closed;
 static{System.loadLibrary("adblock_ffi");}
 private AdblockEngine(long p){if(p==0)throw new IllegalStateException("Native engine returned null");ptr=p;}
 public static AdblockEngine create(){return new AdblockEngine(nativeCreate());}
 private static native long nativeCreate();
 private static native void nativeDestroy(long p);
 private static native boolean nativeLoadFilterList(long p,String s);
 private static native boolean nativeLoadResources(long p,String s);
 private static native String nativeGetCosmeticResources(long p,String u);
 private static native String nativeCheckNetworkUrls(long p,String u,String s,String t);
 public synchronized boolean loadFilterList(String s){open();return nativeLoadFilterList(ptr,s);}
 public synchronized boolean loadResources(String s){open();return nativeLoadResources(ptr,s);}
 public synchronized Decision check(String u,String s,String t){
  if(closed||ptr==0)return Decision.allow();
  try{String j=nativeCheckNetworkUrls(ptr,u,s,t);if(j==null||j.isEmpty())return Decision.allow();JSONObject o=new JSONObject(j);
   return new Decision(o.optBoolean("matched"),o.isNull("redirect")?null:o.optString("redirect"),o.isNull("rewritten_url")?null:o.optString("rewritten_url"));
  }catch(Throwable x){Log.w(TAG,"Network check failed open",x);return Decision.allow();}
 }
 public synchronized Cosmetics cosmetics(String u){
  if(closed||ptr==0)return null;
  try{String j=nativeGetCosmeticResources(ptr,u);if(j==null||j.isEmpty())return null;JSONObject o=new JSONObject(j);JSONArray a=o.optJSONArray("selectors");StringBuilder css=new StringBuilder();
   if(a!=null)for(int i=0;i<Math.min(a.length(),5000);i++){String s=a.optString(i,"");if(!s.isEmpty()){if(css.length()>0)css.append('\n');css.append(s).append(" { display: none !important; }");}}
   return new Cosmetics(css.toString(),o.optString("js",""));
  }catch(Throwable x){Log.w(TAG,"Cosmetic check failed",x);return null;}
 }
 private void open(){if(closed||ptr==0)throw new IllegalStateException("Engine closed");}
 public synchronized void close(){if(!closed&&ptr!=0){nativeDestroy(ptr);ptr=0;closed=true;}}
 public static final class Decision{
  public final boolean matched;public final String redirect,rewritten;
  Decision(boolean m,String r,String w){matched=m;redirect=r;rewritten=w;}
  static Decision allow(){return new Decision(false,null,null);}
 }
 public static final class Cosmetics{
  public final String css,js;Cosmetics(String c,String j){css=c;js=j;}
 }
}
