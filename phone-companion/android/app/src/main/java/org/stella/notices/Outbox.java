package org.stella.notices;

import android.Manifest;
import android.content.*;
import android.content.pm.PackageManager;
import android.security.keystore.*;
import android.util.AtomicFile;
import org.json.JSONObject;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.*;
import javax.crypto.*;
import javax.crypto.spec.GCMParameterSpec;

final class Outbox {
    private static final String ALIAS = "org.stella.notices.v1";
    private static final String PROFILE = "paired";
    private static final String SEEN = "seen";
    private static final long KEEP = 31L*86400000;
    private final File directory;
    private final Context context;
    private final KeyStore store;
    private final ComponentName receiver;
    private final PackageManager pm;

    Outbox(Context c) throws Exception {
        context = c.getApplicationContext();
        pm = context.getPackageManager();
        receiver = new ComponentName(context,CourtReceiver.class);
        directory = new File(context.getNoBackupFilesDir(),"court-notices");
        if (!directory.isDirectory() && !directory.mkdir()) throw new IOException();
        store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
    }

    boolean paired() { return new File(directory,PROFILE).isFile(); }
    boolean enabled() { return pm.getComponentEnabledSetting(receiver)==PackageManager.COMPONENT_ENABLED_STATE_ENABLED; }
    boolean active() {
        return paired() && context.checkSelfPermission(Manifest.permission.RECEIVE_SMS)==PackageManager.PERMISSION_GRANTED
            && enabled();
    }
    void enable(JSONObject profile) throws Exception {
        synchronized (Outbox.class) {
            if (paired() || pending().length != 0) throw new SecurityException();
            KeyGenerator generator = KeyGenerator.getInstance("AES","AndroidKeyStore");
            generator.init(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setKeySize(256)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
            generator.generateKey();
            InboxJob.clear(context);
            write(PROFILE,PROFILE,profile.put("contentSince",System.currentTimeMillis()));
            pm.setComponentEnabledSetting(receiver,PackageManager.COMPONENT_ENABLED_STATE_ENABLED,PackageManager.DONT_KILL_APP);
        }
    }
    void approveContent() throws Exception {
        synchronized (Outbox.class) {
            if (active()) write(PROFILE,PROFILE,profile().put("contentSince",System.currentTimeMillis()));
        }
    }
    void stop() {
        synchronized (Outbox.class) {
            pm.setComponentEnabledSetting(receiver,PackageManager.COMPONENT_ENABLED_STATE_DISABLED,PackageManager.DONT_KILL_APP);
            InboxJob.clear(context);
        }
    }
    void forget() throws Exception {
        synchronized (Outbox.class) {
            stop();
            store.deleteEntry(ALIAS);
            File[] files = directory.listFiles();
            if (files == null) throw new IOException();
            for (File file:files) if (!file.delete()) throw new IOException();
        }
    }

    private void write(String name,String contextID,JSONObject data) throws Exception {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE,store.getKey(ALIAS,null));
        if (cipher.getIV().length!=12) throw new SecurityException();
        cipher.updateAAD(contextID.getBytes(StandardCharsets.UTF_8));
        byte[] sealed = cipher.doFinal(data.toString().getBytes(StandardCharsets.UTF_8));
        AtomicFile file = new AtomicFile(new File(directory,name));
        FileOutputStream out = file.startWrite();
        try {
            out.write(cipher.getIV());
            out.write(sealed);
            file.finishWrite(out);
        } catch (Exception e) { file.failWrite(out); throw e; }
        // Do not move a recovery checkpoint on a failed rename or truncated write.
        byte[] saved=file.readFully();
        if (saved.length!=sealed.length+12 || !Arrays.equals(cipher.getIV(),Arrays.copyOf(saved,12)) ||
            !Arrays.equals(sealed,Arrays.copyOfRange(saved,12,saved.length))) throw new IOException();
    }
    private JSONObject read(String name,String contextID) throws Exception {
        byte[] bytes = new AtomicFile(new File(directory,name)).readFully();
        if (bytes.length<28 || bytes.length>(name.equals(SEEN)?4194304:65536)) throw new SecurityException();
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE,store.getKey(ALIAS,null),new GCMParameterSpec(128,bytes,0,12));
        cipher.updateAAD(contextID.getBytes(StandardCharsets.UTF_8));
        return new JSONObject(new String(cipher.doFinal(bytes,12,bytes.length-12),StandardCharsets.UTF_8));
    }
    String[] pending() throws IOException {
        String[] files = directory.list((dir,name)->name.matches("[0-9a-f-]{36}\\.pending"));
        if (files == null) throw new IOException();
        return files;
    }
    JSONObject profile() throws Exception {
        synchronized (Outbox.class) { return read(PROFILE,PROFILE); }
    }
    private String identity(JSONObject profile, String name) throws Exception {
        return ALIAS+"/"+profile.getString("workspace")+"/"+profile.getString("device")+"/"+name;
    }
    // Both sources can arrive first. Only match opposite sources, one to one.
    // Keep the original event ID after a receipt so a later inbox scan cannot resend it.
    private JSONObject index(JSONObject profile,String[] pending) throws Exception {
        JSONObject seen = new File(directory,SEEN).exists() ? read(SEEN,identity(profile,SEEN)) : new JSONObject();
        Set<String> live = new HashSet<>();
        for (String file:pending) {
            String id = file.substring(0,36);
            live.add(id);
            if (!seen.has(id)) {
                // A process death can separate the atomic queue write and the index update.
                JSONObject local = read(file,identity(profile,file)).optJSONObject("_local");
                if (local!=null) seen.put(id,local);
            }
        }
        long cutoff = System.currentTimeMillis()-KEEP;
        for (Iterator<String> it=seen.keys();it.hasNext();) {
            String id=it.next();
            if (!live.contains(id) && seen.getJSONObject(id).getLong("at")<cutoff) it.remove();
        }
        return seen;
    }
    private void saveIndex(JSONObject profile,JSONObject seen) throws Exception {
        if (seen.length()>16000) throw new IOException();
        write(SEEN,identity(profile,SEEN),seen);
    }
    boolean capture(String sender,String body,long at,long sent,long row,long generation) throws Exception {
        synchronized (Outbox.class) {
            if (!active()) throw new SecurityException();
            JSONObject profile=profile();
            if (generation<=0 || profile.optLong("contentSince")!=generation) throw new SecurityException();
            sender=sender.trim();
            String digest=Base64.getEncoder().encodeToString(MessageDigest.getInstance("SHA-256")
                .digest((sender+"\0"+body).getBytes(StandardCharsets.UTF_8)));
            String[] pending=pending();
            JSONObject seen=index(profile,pending);
            JSONObject match=null;
            long closest=Long.MAX_VALUE;
            for (Iterator<String> it=seen.keys();it.hasNext();) {
                JSONObject m=seen.getJSONObject(it.next());
                if (!digest.equals(m.getString("digest"))) continue;
                if (row>0 && m.optLong("row")==row && m.optLong("date")==at) return false;
                if (row>0 ? m.has("row") : m.has("broadcast")) continue;
                long delta=Math.abs(at-m.getLong("at"));
                if (Policy.sameDelivery(delta,sent,m.optLong("sent")) && delta<closest) {
                    match=m;
                    closest=delta;
                }
            }
            JSONObject meta=match==null ? new JSONObject().put("digest",digest).put("at",at).put("sent",sent) : match;
            if (row>0) meta.put("row",row).put("date",at);
            else meta.put("broadcast",true);
            if (match!=null) {
                saveIndex(profile,seen);
                return false;
            }
            if (pending.length>=250 || seen.length()>=16000) throw new IOException();
            String id = UUID.randomUUID().toString(), name = id+".pending";
            JSONObject item = new JSONObject().put("id",id).put("mode","auto_content").put("sender",sender)
                .put("received_at",Instant.ofEpochMilli(at).toString()).put("body",body).put("_local",meta);
            write(name,identity(profile,name),item);
            saveIndex(profile,seen.put(id,meta));
            return true;
        }
    }
    JSONObject item(JSONObject profile, String name) throws Exception {
        JSONObject value = read(name,identity(profile,name));
        String mode=value.getString("mode"), sender=value.getString("sender"), body=value.getString("body");
        boolean valid="auto".equals(mode) ? Policy.legacy(sender,body) :
            "auto_content".equals(mode) && profile.optLong("contentSince")>0 && Policy.notice(sender,body)!=null;
        if (!name.equals(value.getString("id")+".pending") || !valid) throw new SecurityException();
        value.remove("_local");
        return value;
    }
    void confirmed(JSONObject profile,String name) throws Exception {
        synchronized (Outbox.class) {
            if (!paired() || !profile().getString("device").equals(profile.getString("device"))) return;
            if (new File(directory,name).isFile() && read(name,identity(profile,name)).has("_local")) {
                String key=identity(profile,SEEN);
                if (!new File(directory,SEEN).exists() || !read(SEEN,key).has(name.substring(0,36)))
                    saveIndex(profile,index(profile,pending()));
            }
            if (!new File(directory,name).delete()) throw new IOException();
        }
    }
}
