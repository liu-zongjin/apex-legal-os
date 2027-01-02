package org.stella.notices;

import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.view.*;
import android.widget.*;
import java.text.DateFormat;
import java.util.Date;

/** One visible enrollment path. Only results from the in-app scanner can supply a destination. */
public final class PairActivity extends Activity {
    private static final int CAMERA=101, SCAN=102, SMS=103, READ=104;
    private TextView title, detail, health;
    private Button primary, secondary, retry, disconnect;
    private String[] ticket;
    private boolean busy;
    private boolean visible;
    private boolean showChecks;
    // Only UI state. The operating system is always the source of truth for permissions.
    private SharedPreferences setup;
    private long ticketUntil;
    private String issue="";
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable progress = this::refresh;
    private int dp(int n) { return Math.round(n*getResources().getDisplayMetrics().density); }
    private GradientDrawable shape(int color) {
        GradientDrawable bg=new GradientDrawable();
        bg.setColor(color);
        bg.setCornerRadius(dp(16));
        return bg;
    }
    private LinearLayout column() {
        LinearLayout l=new LinearLayout(this);
        l.setOrientation(LinearLayout.VERTICAL);
        return l;
    }
    private TextView label(LinearLayout parent,String text,int size,int color,boolean bold) {
        TextView v=new TextView(this);
        v.setTextColor(color);
        v.setTextSize(size);
        v.setLineSpacing(dp(3),1);
        v.setPadding(0,dp(6),0,dp(6));
        v.setText(text);
        if (bold) v.setTypeface(Typeface.DEFAULT_BOLD);
        parent.addView(v);
        return v;
    }
    private Button button(LinearLayout parent,boolean filled) {
        Button b=new Button(this);
        b.setBackground(shape(filled?0xff921e29:0xfff8edef));
        b.setTextColor(filled?Color.WHITE:0xff871c25);
        b.setMinHeight(dp(52));
        b.setTextSize(16);
        LinearLayout.LayoutParams layout=new LinearLayout.LayoutParams(-1,-2);
        layout.topMargin=dp(14);
        parent.addView(b,layout);
        return b;
    }
    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        setup=getSharedPreferences("setup",MODE_PRIVATE);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        ScrollView scroll=new ScrollView(this);
        scroll.setBackgroundColor(0xfff5f5f7);
        scroll.setFitsSystemWindows(true);
        LinearLayout page=column();
        page.setPadding(dp(23),dp(30),dp(23),dp(44));
        scroll.addView(page);
        label(page,"✦   Stella",20,0xff921e29,true);
        label(page,"司法短信助手",29,0xff192c37,true).setPadding(0,0,0,dp(24));
        LinearLayout card=column();
        card.setPadding(dp(20),dp(16),dp(20),dp(20));
        card.setBackground(shape(Color.WHITE));
        page.addView(card);
        title=label(card,"检查授权…",20,0xff192c37,true);
        detail=label(card,"",15,0xff465865,false);
        health=label(card,"",14,0xff921e29,false);
        health.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        primary=button(card,true);
        secondary=button(card,false);
        retry=button(card,false);
        disconnect=button(card,false);
        label(page,"隐私与范围",16,0xff192c37,true).setPadding(0,dp(27),0,dp(4));
        label(page,"助手在手机上按内容识别各号码发来的司法通知，过滤常见验证码。匹配的原文、发件人和时间只发给配对电脑。识别可能有误，请保留手机原短信。",14,0xff465865,false);
        setContentView(scroll);
    }
    private void show(String heading,String explanation,String action,Runnable click) {
        title.setText(heading);
        detail.setText(explanation);
        health.setText(issue);
        health.setVisibility(issue.isEmpty()?View.GONE:View.VISIBLE);
        primary.setText(action);
        primary.setVisibility(action.isEmpty()?View.GONE:View.VISIBLE);
        primary.setOnClickListener(v -> click.run());
        secondary.setVisibility(View.GONE);
        retry.setVisibility(View.GONE);
        disconnect.setVisibility(View.GONE);
    }
    private void alternative(String text,Runnable action) {
        secondary.setText(text);
        secondary.setVisibility(View.VISIBLE);
        secondary.setOnClickListener(v -> action.run());
    }
    private void settings() {
        try {
            startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,Uri.parse("package:"+getPackageName())));
        } catch (ActivityNotFoundException | SecurityException unavailable) {
            issue="请打开系统设置，在应用列表中找到 Stella 短信助手。";
            health.setText(issue);
            health.setVisibility(View.VISIBLE);
        }
    }
    private void scan() {
        ticket=null;
        issue="";
        if (!hasSms()) { refresh(); return; }
        if (checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED)
            requestPermissions(new String[]{Manifest.permission.CAMERA},CAMERA);
        else startActivityForResult(new Intent(this,ScanActivity.class),SCAN);
    }
    private boolean hasSms() {
        return checkSelfPermission(Manifest.permission.RECEIVE_SMS)==PackageManager.PERMISSION_GRANTED;
    }
    private void askSms() {
        issue="";
        if (hasSms()) refresh();
        else requestPermissions(new String[]{Manifest.permission.RECEIVE_SMS},SMS);
    }
    private void prepareSms() {
        // No pair token, delivery job or active receiver while the user checks system settings.
        ticket=null;
        if (setup.getBoolean("smsBlocked",false)) {
            show("手机还没允许收件",
                "点「打开助手设置」，确认上方是「Stella 短信助手」。\n\n"
                +"如果系统提示受限，只有信任此助手才点右上角「⋮ → 允许受限制的设置」。然后返回这里点「再试一次」。\n\n"
                +"也可以在「权限 → 短信」里允许。系统可能同时允许读取旧短信。仍被拦截时请停下，保留安全防护。",
                "打开助手设置",this::settings);
            alternative("再试一次",this::askSms);
        } else {
            show("先允许接收新短信",
                "在手机上点「允许」。连上自己的电脑后，助手才会开始收件。\n\n"
                +"系统可能同时允许读取已有短信。只有你开启自动补漏，助手才会检查收件箱。助手不会发短信。",
                "允许接收新短信",this::askSms);
        }
        disconnect.setText("暂不连接");
        disconnect.setVisibility(View.VISIBLE);
        disconnect.setOnClickListener(v->finish());
    }
    @Override protected void onResume() {
        super.onResume();
        visible=true;
        refresh();
        InboxJob.resume(this);
    }
    private void recovery() {
        if (InboxJob.enabled(this)) {
            new AlertDialog.Builder(this).setTitle("自动补漏已开启")
                .setItems(new String[]{"现在检查","补查以前的短信","关闭自动补漏"},(dialog,choice)->{
                    if (choice==0) InboxJob.resume(this);
                    if (choice==1) history();
                    if (choice==2) InboxJob.clear(this);
                    refresh();
                }).setNegativeButton("返回",null).show();
            return;
        }
        new AlertDialog.Builder(this).setTitle("开启自动补漏？")
            .setMessage("手机可能在锁屏时漏掉提醒。允许读取短信后，助手会从现在起定期检查收件箱，在手机上按内容筛选，匹配的司法通知会自动发给配对电脑。\n\n不开启也能接收新短信。")
            .setNegativeButton("暂不开启",null).setPositiveButton("开启补漏",(dialog,which)->{
                if (InboxJob.permitted(this)) { InboxJob.enable(this); refresh(); }
                else requestPermissions(new String[]{Manifest.permission.READ_SMS},READ);
            }).show();
    }
    private void history() {
        new AlertDialog.Builder(this).setTitle("想往前查多久？")
            .setItems(new String[]{"最近 1 天","最近 7 天","最近 30 天"},(dialog,choice)->{
                int days=new int[]{1,7,30}[choice];
                new AlertDialog.Builder(this).setTitle("补查最近 "+days+" 天？")
                    .setMessage("仅这一次。助手会读取这段时间内的收件箱，把识别出的司法通知补发到配对电脑。可能误收提到司法机构的私人短信。")
                    .setNegativeButton("取消",null).setPositiveButton("确认补查",(d,w)->{
                        InboxJob.history(this,days);
                        refresh();
                    }).show();
            }).setNegativeButton("返回",null).show();
    }
    private String recoveryStatus() {
        SharedPreferences prefs=InboxJob.state(this);
        if (!InboxJob.enabled(this)) return prefs.getLong("since",0)>0 ?
            "补漏已暂停。请检查读取短信权限。" : "担心锁屏漏收？可开启自动补漏。";
        if (prefs.getBoolean("failed",false)) return "补查未完成。请检查短信权限、存储空间和待发数量，稍后会重试。";
        if (prefs.getBoolean("deferred",false)) return "系统暂未安排定期检查。打开助手也会补查。";
        if (prefs.getLong("history",0)>0) return "正在补查以前的短信…";
        if (prefs.contains("historyDone") && prefs.getBoolean("emptyHistory",false))
            return "所选时间内没有可读短信。如果收件箱里有短信，请检查读取权限。";
        long last=prefs.getLong("checked",0);
        return last==0?"正在检查有无漏收…":"自动补漏已开启。上次检查 "+DateFormat.getTimeInstance(DateFormat.SHORT).format(new Date(last))
            +(prefs.contains("historyDone")?"。已完成此前的补查。":"");
    }
    @Override protected void onPause() { visible=false; handler.removeCallbacks(progress); super.onPause(); }
    private void refresh() {
        handler.removeCallbacks(progress);
        if (busy) { show("正在验证电脑","请保持手机和电脑连接同一无线局域网。","",null); return; }
        try {
            Outbox inbox=new Outbox(this);
            if (!inbox.paired()) {
                showChecks=false;
                if (!hasSms()) { prepareSms(); return; }
                if (setup.contains("smsBlocked")) {
                    setup.edit().remove("smsBlocked").apply();
                    issue="";
                }
                if (ticket!=null && SystemClock.elapsedRealtime()>=ticketUntil) {
                    ticket=null;
                    issue="配对码已过期，请在电脑上刷新后扫码。";
                }
                if (ticket==null) {
                    boolean cameraBlocked=setup.getBoolean("cameraBlocked",false)
                        && checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED;
                    if (cameraBlocked) {
                        show("扫码需要相机","点「打开助手设置」，在「权限 → 相机」里允许使用，再回到这里。只在扫码时用相机。",
                            "打开助手设置",this::settings);
                        alternative("重新扫码",this::scan);
                    } else {
                        if (setup.contains("cameraBlocked")) {
                            setup.edit().remove("cameraBlocked").apply();
                            issue="";
                        }
                        show("现在连接电脑","手机和电脑连上同一个 Wi-Fi。\n\n电脑上点「显示自动收件码」，用下方按钮扫码。相机权限可选「仅这一次」。",
                            "扫描自动收件码",this::scan);
                    }
                } else {
                    show("两行都和电脑上一样吗？","电脑地址  "+ticket[1]+"\n证书指纹  "+ticket[2].substring(0,12)
                        +"\n\n确认后开始收件。助手在手机上按内容筛选所有号码的司法通知，只发到这台电脑。","一致，允许自动收件",this::connect);
                    alternative("不一致，重新扫码",this::scan);
                    if (visible) handler.postDelayed(progress,Math.max(1,ticketUntil-SystemClock.elapsedRealtime()));
                }
                return;
            }
            ticket=null;
            int count=inbox.pending().length;
            if (!inbox.enabled()) {
                show("授权已停止","请检查电脑授权和证书。还有 "+count+" 条待发，解除前请核对手机原件。","",null);
            } else if (!inbox.active()) {
                show("需要新短信权限","请在应用设置中允许接收短信。恢复后继续使用原电脑，无需重新扫码。","打开应用设置",this::settings);
            } else if (inbox.profile().optLong("contentSince")==0) {
                show("确认新的收件范围","现在可按内容识别所有号码发来的司法通知。确认后才开始筛选新短信，不查以前的短信。原来的待发通知仍会重试。",
                    "同意，开始按内容收件",()->{
                        try { inbox.approveContent(); refresh(); }
                        catch (Exception e) { issue="未能保存选择，请检查手机存储空间。"; refresh(); }
                    });
            } else {
                issue="";
                var stats=getSharedPreferences("health",MODE_PRIVATE);
                long last=stats.getLong("lastReceipt",0);
                boolean limited=getSystemService(ActivityManager.class).isBackgroundRestricted();
                if (stats.getBoolean("failed",false)) issue="曾有收件未完成，请检查存储空间并核对原短信。";
                if (count>=250) issue="待发已满。请先连回电脑补发，保留原短信，再检查漏收。";
                else if (count>0 && stats.getBoolean("rejected",false))
                    issue="电脑未接受部分通知。请核对电脑上的 Stella 版本并保留原短信。";
                String latest=last==0?"还没有收到第一条司法通知。":
                    "上次收妥  "+DateFormat.getDateTimeInstance(DateFormat.SHORT,DateFormat.SHORT).format(new Date(last));
                if (showChecks) {
                    String battery=getSystemService(PowerManager.class).isPowerSaveMode()?"省电模式已开启，投递可能延后。":"";
                    show("锁屏收件检查","已允许接收新短信。"+(limited?"系统已限制后台活动。":"系统未报告后台限制。")+battery
                        +"\n"+recoveryStatus()
                        +"\n\n"+latest+"\n本机待发 "+count+" 条。"
                        +"\n\n"+(count>0?"已收到短信。请先确认电脑运行 Stella，并连回原 Wi-Fi。":"若锁屏漏收，请确认未强行停止助手，重启后先解锁一次。")
                        +"\n\n"+Policy.backgroundHelp(Build.BRAND)+"菜单名称因机型而异。无需关闭全局省电或安全防护。",
                        "打开应用设置",this::settings);
                    alternative("返回收件状态",()->{ showChecks=false; refresh(); });
                } else {
                    show(limited?"后台收件受限":"已开启自动收件",latest+"\n"
                        +(count>0?"待发 "+count+" 条。连接原电脑后将自动重试。":"在电脑「司法短信」查看新通知。")
                        +"\n\n"+recoveryStatus()+(limited?"\n请检查本应用的后台权限。":""),
                        InboxJob.enabled(this)?"补漏设置与历史补查":"开启自动补漏（可选）",this::recovery);
                    alternative("锁屏收件检查",()->{ showChecks=true; refresh(); });
                    if (count>0) {
                        retry.setVisibility(View.VISIBLE);
                        retry.setText("立即补发");
                        retry.setEnabled(true);
                        retry.setOnClickListener(v->{
                            try {
                                DeliveryJob.retryNow(this);
                                retry.setText("正在连接电脑…");
                                retry.setEnabled(false);
                            } catch (RuntimeException blocked) {
                                retry.setText("暂时无法补发，点此重试");
                            }
                        });
                    }
                }
                DeliveryJob.schedule(this,true);
                if (count>0) DeliveryJob.schedule(this,false);
                if (visible) handler.postDelayed(progress,4000);
                if (showChecks) return;
            }
            disconnect.setVisibility(View.VISIBLE);
            disconnect.setText("解除配对");
            disconnect.setOnClickListener(v->confirmDisconnect());
        } catch (Exception error) {
            show("设置未完成","无法读取本机授权或安排后台任务。请检查储存和系统权限，保留原短信。","重新检查",this::refresh);
        }
    }
    private void confirmDisconnect() {
        new AlertDialog.Builder(this).setTitle("解除与这台电脑的连接？")
            .setMessage("停止自动收件，并删除本机授权和所有待发副本。系统短信不会被删除。请同时在电脑上解除短信授权。")
            .setNegativeButton("取消",null).setPositiveButton("确认解除",(dialog,which)->{
                try {
                    Outbox box=new Outbox(this);
                    box.stop();
                    DeliveryJob.cancel(this);
                    box.forget();
                    getSharedPreferences("health",MODE_PRIVATE).edit().clear().apply();
                    issue="";
                } catch (Exception e) { issue="解除未完成，请在电脑上撤销短信授权。"; }
                refresh();
            }).show();
    }
    @Override protected void onActivityResult(int request,int result,Intent data) {
        super.onActivityResult(request,result,data);
        if (request!=SCAN || result!=RESULT_OK || data==null) return;
        String code=data.getStringExtra("ticket");
        if (code==null) return;
        try { ticket=Policy.decode(code); ticketUntil=SystemClock.elapsedRealtime()+120000; }
        catch (IllegalArgumentException invalid) { issue="请使用电脑上的自动收件码。"; }
        refresh();
    }
    @Override public void onRequestPermissionsResult(int request,String[] permissions,int[] grants) {
        super.onRequestPermissionsResult(request,permissions,grants);
        boolean granted=grants.length==1 && grants[0]==PackageManager.PERMISSION_GRANTED;
        if (request==CAMERA) {
            if (granted) { scan(); return; }
            setup.edit().putBoolean("cameraBlocked",!shouldShowRequestPermissionRationale(Manifest.permission.CAMERA)).apply();
            issue="扫码需要相机权限，仅在扫码页使用。";
        } else if (request==SMS) {
            boolean blocked=!granted && !shouldShowRequestPermissionRationale(Manifest.permission.RECEIVE_SMS);
            setup.edit().putBoolean("smsBlocked",blocked).apply();
            issue=granted || blocked ? "" : "尚未开启收件。可以稍后再试。";
        } else if (request==READ) {
            if (granted) InboxJob.enable(this);
            else new AlertDialog.Builder(this).setTitle("未开启自动补漏")
                .setMessage("若想补漏，请在应用权限中允许读取短信，再回这里开启。只要保留接收新短信权限，仍可接收新通知。找不到短信权限时，请保留系统安全设置。")
                .setNegativeButton("知道了",null).setPositiveButton("打开应用设置",(d,w)->settings()).show();
        }
        refresh();
    }
    private void connect() {
        if (ticket==null || busy) return;
        if (!hasSms() || SystemClock.elapsedRealtime()>=ticketUntil) { refresh(); return; }
        String[] confirmed=ticket;
        ticket=null;
        busy=true;
        refresh();
        DeliveryJob.WORKER.execute(()->{
            String message="";
            try {
                Outbox inbox=new Outbox(this);
                if (!inbox.paired() && checkSelfPermission(Manifest.permission.RECEIVE_SMS)==PackageManager.PERMISSION_GRANTED) {
                    inbox.enable(LocalClient.pair(this,confirmed));
                    DeliveryJob.schedule(this,true);
                }
            } catch (LocalClient.Rejected rejected) {
                message="配对码已失效，请在电脑刷新自动收件码。";
            } catch (javax.net.ssl.SSLException | SecurityException blocked) {
                message="电脑身份未通过核验，请检查地址和证书。";
            } catch (Exception error) {
                message="未能完成配对。请保持电脑运行，并确认同一 Wi-Fi 可互访。";
            }
            String result=message;
            runOnUiThread(()->{
                if (isDestroyed()) return;
                busy=false;
                issue=result;
                refresh();
            });
        });
    }
}
