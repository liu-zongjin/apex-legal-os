package org.stella.notices;

import android.content.*;
import android.provider.Telephony;
import android.telephony.SmsMessage;
import java.util.concurrent.Executors;
import java.util.concurrent.ExecutorService;

public final class CourtReceiver extends BroadcastReceiver {
    private static final ExecutorService CAPTURE = Executors.newSingleThreadExecutor();

    @Override public void onReceive(Context context, Intent event) {
        // Only the protected framework event. Optional inbox access is separate.
        if (!Telephony.Sms.Intents.SMS_RECEIVED_ACTION.equals(event.getAction())) return;
        final PendingResult pending = goAsync();
        final Context app = context.getApplicationContext();
        final long received = System.currentTimeMillis();
        CAPTURE.execute(() -> {
            try {
                Outbox outbox = new Outbox(app);
                if (!outbox.active()) return;
                long generation=outbox.profile().optLong("contentSince");
                if (generation<=0 || received<generation) return;
                InboxJob.afterMessage(app);
                SmsMessage[] messages = Telephony.Sms.Intents.getMessagesFromIntent(event);
                if (messages == null || messages.length == 0 || messages.length > 32) return;
                Object[] pdus = (Object[]) event.getExtras().get("pdus");
                if (pdus==null || pdus.length!=messages.length) return;
                Object subscription = event.getExtras().get("subscription");
                if (messages.length>1 && (!(subscription instanceof Number) ||
                        ((Number)subscription).longValue()<0)) return;
                String[] senders = new String[messages.length], parts = new String[messages.length];
                for (int i=0;i<messages.length;i++) {
                    if (messages[i]==null) return;
                    senders[i] = messages[i].getOriginatingAddress();
                    parts[i] = messages[i].getMessageBody();
                }
                String text = Policy.notice(senders,parts);
                if (text==null) return;
                if (outbox.capture(senders[0],text,received,messages[0].getTimestampMillis(),0,generation))
                    DeliveryJob.schedule(app,false);
            } catch (Exception error) {
                // Only an error flag, never SMS bodies, numbers, credentials or exception details.
                app.getSharedPreferences("health",Context.MODE_PRIVATE).edit().putBoolean("failed",true).apply();
            } finally { pending.finish(); }
        });
    }
}
