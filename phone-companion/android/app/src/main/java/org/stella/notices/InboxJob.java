package org.stella.notices;

import android.Manifest;
import android.app.job.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.os.SystemClock;
import android.provider.Telephony;
import java.io.IOException;
import java.util.concurrent.*;
import java.util.function.BooleanSupplier;

/** Optional local recovery. No network constraint, SMS bodies or phone numbers in job state. */
public final class InboxJob extends JobService {
    private static final int PERIODIC=1843, CHECK=1844;
    private static final ExecutorService WORKER=Executors.newSingleThreadExecutor();
    private final ConcurrentMap<Integer,JobParameters> running=new ConcurrentHashMap<>();
    private static final String[] FIELDS={"_id","date","date_sent","address","body"};

    static SharedPreferences state(Context c) {
        return c.getSharedPreferences("recovery",Context.MODE_PRIVATE);
    }
    static boolean permitted(Context c) {
        return c.checkSelfPermission(Manifest.permission.READ_SMS)==PackageManager.PERMISSION_GRANTED;
    }
    static boolean enabled(Context c) {
        return state(c).getLong("since",0)>0 && permitted(c);
    }
    static void clear(Context c) {
        synchronized (Outbox.class) {
            state(c).edit().clear().commit();
            JobScheduler scheduler=c.getSystemService(JobScheduler.class);
            scheduler.cancel(PERIODIC);
            scheduler.cancel(CHECK);
        }
    }
    static void enable(Context c) {
        synchronized (Outbox.class) {
            if (!permitted(c) || enabled(c)) return;
            state(c).edit().clear().putLong("since",System.currentTimeMillis()).commit();
        }
        resume(c);
    }
    static void history(Context c,int days) {
        synchronized (Outbox.class) {
            if (!enabled(c) || (days!=1 && days!=7 && days!=30)) return;
            long now=System.currentTimeMillis();
            state(c).edit().putLong("history",now-days*86400000L).putLong("until",now)
                .remove("pastRow").remove("historyDone").commit();
        }
        resume(c);
    }
    private static void schedule(Context c,int id) {
        JobScheduler scheduler=c.getSystemService(JobScheduler.class);
        if (scheduler.getPendingJob(id)!=null) return;
        JobInfo.Builder job=new JobInfo.Builder(id,new ComponentName(c,InboxJob.class)).setPersisted(true);
        if (id==PERIODIC) job.setPeriodic(15*60*1000L);
        else job.setMinimumLatency(3000).setBackoffCriteria(30000L,JobInfo.BACKOFF_POLICY_EXPONENTIAL);
        if (scheduler.schedule(job.build())!=JobScheduler.RESULT_SUCCESS) throw new IllegalStateException();
    }
    static void afterMessage(Context c) {
        if (!enabled(c)) return;
        try { schedule(c,CHECK); }
        catch (RuntimeException e) { state(c).edit().putBoolean("deferred",true).apply(); }
    }
    static void resume(Context context) {
        Context c=context.getApplicationContext();
        if (!enabled(c)) return;
        WORKER.execute(()->{
            synchronized (Outbox.class) {
                if (!enabled(c)) return;
                try {
                    schedule(c,PERIODIC);
                    state(c).edit().remove("deferred").apply();
                } catch (RuntimeException e) { state(c).edit().putBoolean("deferred",true).apply(); }
            }
            if (scan(c,()->true)) afterMessage(c);
        });
    }
    @Override public boolean onStartJob(JobParameters job) {
        int id=job.getJobId();
        running.put(id,job);
        WORKER.execute(()->{
            boolean retry=scan(this,()->running.get(id)==job);
            if (running.remove(id,job)) {
                if (retry && id==PERIODIC) afterMessage(this);
                jobFinished(job,retry && id==CHECK);
            }
        });
        return true;
    }
    @Override public boolean onStopJob(JobParameters job) {
        running.remove(job.getJobId(),job);
        return job.getJobId()==CHECK && enabled(this);
    }

    private static boolean scan(Context c,BooleanSupplier running) {
        SharedPreferences prefs=state(c);
        long since=prefs.getLong("since",0);
        if (since==0 || !permitted(c) || !running.getAsBoolean()) return false;
        try {
            Outbox box=new Outbox(c);
            if (!box.active()) return false;
            long generation=box.profile().optLong("contentSince");
            if (generation==0 || since<generation) return false;
            long deadline=SystemClock.elapsedRealtime()+20000;
            BooleanSupplier allowed=()->running.getAsBoolean() && prefs.getLong("since",0)==since
                && permitted(c) && box.active();
            if (batch(c,box,allowed,generation,since,0,deadline)) return true;
            long from=prefs.getLong("history",0), until=prefs.getLong("until",0);
            if (from>0 && until>from && batch(c,box,allowed,generation,from,until,deadline)) return true;
            synchronized (Outbox.class) {
                if (allowed.getAsBoolean()) prefs.edit().putLong("checked",System.currentTimeMillis()).remove("failed").apply();
            }
            return false;
        } catch (Exception blocked) {
            if (prefs.getLong("since",0)==since) prefs.edit().putBoolean("failed",true).apply();
            return true;
        } finally {
            try {
                Outbox box=new Outbox(c);
                if (box.active() && box.pending().length>0) DeliveryJob.schedule(c,false);
            } catch (Exception ignored) { /* The independent delivery job rechecks on Wi-Fi. */ }
        }
    }

    // Seek by row, not SMSC time. A late insertion can carry an earlier message date.
    // A user-selected history window has its own checkpoint and a fixed end.
    private static boolean batch(Context c,Outbox box,BooleanSupplier allowed,long generation,
            long from,long until,long deadline) throws Exception {
        boolean history=until>0;
        SharedPreferences prefs=state(c);
        String checkpoint=history?"pastRow":"row";
        long after=prefs.getLong(checkpoint,0);
        BooleanSupplier valid=()->allowed.getAsBoolean() && (!history ||
            (prefs.getLong("history",0)==from && prefs.getLong("until",0)==until));
        if (!valid.getAsBoolean()) return false;
        String selection="_id > ? AND date >= ?"+(history?" AND date <= ?":"");
        String[] args=history?new String[]{""+after,""+from,""+until}:new String[]{""+after,""+from};
        try (Cursor rows=c.getContentResolver().query(Telephony.Sms.Inbox.CONTENT_URI,FIELDS,selection,args,"_id ASC")) {
            if (rows==null) throw new IOException();
            int count=0;
            boolean more=false;
            while (valid.getAsBoolean() && rows.moveToNext()) {
                if (count++>=128 || SystemClock.elapsedRealtime()>=deadline) { more=true; break; }
                long row=rows.getLong(0), at=rows.getLong(1);
                if (row<=after || at<from || (history && at>until)) throw new IOException();
                String sender=rows.getString(3);
                String body=Policy.notice(sender,rows.getString(4));
                if (body!=null) {
                    synchronized (Outbox.class) {
                        if (!valid.getAsBoolean()) return false;
                        box.capture(sender,body,at,rows.getLong(2),row,generation);
                    }
                }
                after=row;
            }
            synchronized (Outbox.class) {
                if (!valid.getAsBoolean()) return false;
                SharedPreferences.Editor change=prefs.edit().putLong(checkpoint,after);
                if (history && !more) change.remove("history").remove("pastRow").remove("until")
                    .putLong("historyDone",System.currentTimeMillis()).putBoolean("emptyHistory",after==0);
                if (!change.commit()) throw new IOException();
            }
            return more;
        }
    }
}
