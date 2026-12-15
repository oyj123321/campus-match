package cn.com.campusmatch.app;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.view.*;
import android.webkit.*;
import android.widget.*;

public final class MainActivity extends Activity {
    static final String HOME="https://campusmatch.com.cn/";
    WebView site;
    LinearLayout error;
    ProgressBar progress;
    String retry=HOME;
    static boolean local(Uri uri) {
        return "https".equals(uri.getScheme()) && "campusmatch.com.cn".equalsIgnoreCase(uri.getHost())
            && (uri.getPort()==-1 || uri.getPort()==443) && uri.getUserInfo()==null;
    }
    void outside(Uri uri) {
        String s=uri.getScheme();
        if (!"https".equals(s) && !"mailto".equals(s) && !"tel".equals(s)) return;
        try { startActivity(new Intent(Intent.ACTION_VIEW,uri)); }
        catch (android.content.ActivityNotFoundException ignored) {
            Toast.makeText(this,"没有可打开此链接的应用",Toast.LENGTH_SHORT).show();
        }
    }
    private String getStringVersion() {
        try { return getPackageManager().getPackageInfo(getPackageName(),0).versionName; }
        catch (android.content.pm.PackageManager.NameNotFoundException e) { return "unknown"; }
    }
    @Override public void onCreate(Bundle bundle) {
        super.onCreate(bundle);
        FrameLayout root=new FrameLayout(this);
        root.setFitsSystemWindows(true);
        root.setBackgroundColor(0xff151515);
        site=new WebView(this);
        root.addView(site);
        progress=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);
        root.addView(progress,new FrameLayout.LayoutParams(-1,12,Gravity.TOP));
        error=new LinearLayout(this);
        error.setOrientation(LinearLayout.VERTICAL);
        error.setGravity(Gravity.CENTER);
        error.setBackgroundColor(0xfff7f5ef);
        TextView msg=new TextView(this);
        msg.setText("CampusMatch\n暂时无法连接，请检查网络");
        msg.setTextSize(19);msg.setGravity(Gravity.CENTER);
        error.addView(msg);
        Button button=new Button(this);button.setText("重新连接");
        button.setOnClickListener(v -> site.loadUrl(retry));
        error.addView(button);error.setVisibility(View.GONE);root.addView(error);
        setContentView(root);
        WebSettings s=site.getSettings();
        s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);s.setAllowContentAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setUserAgentString(s.getUserAgentString()+" CampusMatchAndroid/"+getStringVersion());
        CookieManager.getInstance().setAcceptThirdPartyCookies(site,false);
        site.setWebChromeClient(new WebChromeClient(){
            @Override public void onProgressChanged(WebView w,int p) {
                progress.setProgress(p);progress.setVisibility(p==100?View.GONE:View.VISIBLE);
            }
        });
        site.setWebViewClient(new WebViewClient(){
            @Override public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest r){
                if(!r.isForMainFrame()) return false;
                if(local(r.getUrl())) return false;
                if(r.hasGesture()) outside(r.getUrl());
                return true;
            }
            @Override public void onPageFinished(WebView w,String url){
                if (!local(Uri.parse(url))) return;
                CookieManager.getInstance().flush();
                // A fresh root page should never go back to a previous account.
                if (HOME.equals(url)) w.clearHistory();
            }
            @Override public void onPageStarted(WebView w,String url,android.graphics.Bitmap icon){
                error.setVisibility(View.GONE);
            }
            @Override public void onReceivedError(WebView w,WebResourceRequest r,WebResourceError e){
                if(!r.isForMainFrame())return;
                retry=local(r.getUrl()) && "GET".equals(r.getMethod()) ? r.getUrl().toString():HOME;
                error.setVisibility(View.VISIBLE);
            }
        });
        site.setDownloadListener((url,ua,cd,mime,len)->outside(Uri.parse(url)));
        if(bundle==null || site.restoreState(bundle)==null)site.loadUrl(HOME);
    }
    @Override protected void onSaveInstanceState(Bundle b){super.onSaveInstanceState(b);site.saveState(b);}
    @Override protected void onPause(){CookieManager.getInstance().flush();site.onPause();super.onPause();}
    @Override protected void onResume(){super.onResume();site.onResume();}
    @Override public void onBackPressed(){if(site.canGoBack())site.goBack();else super.onBackPressed();}
    @Override protected void onDestroy(){site.destroy();super.onDestroy();}
}
