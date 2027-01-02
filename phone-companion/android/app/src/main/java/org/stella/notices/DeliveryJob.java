package org.stella.notices;

import android.app.job.*;
import android.content.*;
import android.net.*;
import android.os.Build;
import android.os.SystemClock;
import java.util.ArrayDeque;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.*;
import javax.net.ssl.SSLHandshakeException;
import org.json.JSONObject;

public final class DeliveryJob extends JobService {
    private static final int NOW = 1841, RECHECK = 1842;
    static final ExecutorService WORKER = Executors.newSingleThreadExecutor();
    private final ConcurrentMap<Integer,JobParameters> running = new ConcurrentHashMap<>();

    static void schedule(Context context, boolean periodic) {
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        int id = periodic ? RECHECK : NOW;
        if (scheduler.getPendingJob(id)!=null) return;
        NetworkRequest wifi = new NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .addCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN).build();
        JobInfo.Builder job = new JobInfo.Builder(id,new ComponentName(context,DeliveryJob.class))
            .setPersisted(true).setRequiredNetwork(wifi);
        if (periodic) job.setPeriodic(15*60*1000L);
        else {
            // Never require unrestricted battery access. A quota refusal must leave a scheduled retry.
            if (Build.VERSION.SDK_INT>=31) {
                try {
                    if (scheduler.schedule(job.setExpedited(true).build())==JobScheduler.RESULT_SUCCESS) return;
                } catch (IllegalArgumentException unsupported) {
                    // Some schedulers reject this combination of constraints.
                }
                job.setExpedited(false);
            }
            job.setBackoffCriteria(30000L,JobInfo.BACKOFF_POLICY_EXPONENTIAL);
        }
        if (scheduler.schedule(job.build())!=JobScheduler.RESULT_SUCCESS) throw new IllegalStateException();
    }
    static void cancel(Context context) {
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        scheduler.cancel(NOW);
        scheduler.cancel(RECHECK);
    }
    static void retryNow(Context context) {
        // Replace only the delayed one-shot retry. The periodic safety net stays in place.
        context.getSystemService(JobScheduler.class).cancel(NOW);
        schedule(context,false);
    }
    @Override public boolean onStartJob(JobParameters job) {
        int id = job.getJobId();
        running.put(id,job);
        WORKER.execute(()->{
            boolean retry;
            try { retry = drain(job); }
            catch (Exception unavailable) { retry = true; }
            if (running.remove(id,job)) jobFinished(job,retry && id==NOW);
        });
        return true;
    }
    @Override public boolean onStopJob(JobParameters job) {
        running.remove(job.getJobId(),job);
        return job.getJobId()==NOW;
    }
    private boolean drain(JobParameters job) throws Exception {
        Outbox outbox = new Outbox(this);
        if (!outbox.active() || outbox.pending().length==0) return false;
        JSONObject profile = outbox.profile();
        LocalClient client = new LocalClient(this,profile.getString("ip"),profile.getString("pin"),job.getNetwork(),profile);
        long deadline = SystemClock.elapsedRealtime()+45000;
        Set<String> attempted=new HashSet<>();
        ArrayDeque<String> batch=new ArrayDeque<>();
        while (true) {
            if (batch.isEmpty()) {
                for (String file:outbox.pending()) if (attempted.add(file)) batch.add(file);
                if (batch.isEmpty()) break;
            }
            String name=batch.removeFirst();
            if (running.get(job.getJobId())!=job || !outbox.active()) return false;
            if (SystemClock.elapsedRealtime()>=deadline) return true;
            try {
                client.send(outbox.item(profile,name));
                outbox.confirmed(profile,name);
                getSharedPreferences("health",MODE_PRIVATE).edit().putLong("lastReceipt",System.currentTimeMillis()).apply();
            } catch (LocalClient.Rejected rejected) {
                if (rejected.status==401 || rejected.status==403) { outbox.stop(); return false; }
                if (rejected.status!=409 && rejected.status!=422) return true;
                // Keep a rejected original for local review and continue with later records.
                getSharedPreferences("health",MODE_PRIVATE).edit().putBoolean("rejected",true).apply();
            } catch (SSLHandshakeException | SecurityException blocked) {
                outbox.stop();
                return false;
            }
        }
        if (outbox.pending().length>0) return true;
        getSharedPreferences("health",MODE_PRIVATE).edit().remove("rejected").apply();
        return false;
    }
}
