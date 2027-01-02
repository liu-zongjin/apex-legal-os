package org.stella.notices;

import android.content.Context;
import android.net.*;
import org.json.JSONObject;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import javax.net.ssl.*;

final class LocalClient {
    private final String ip;
    private final SSLSocketFactory tls;
    private final ConnectivityManager manager;
    private final Network network;
    private final JSONObject binding;

    // No DNS, public hosts, cellular fallback, proxies, alternate ports or redirects.
    LocalClient(Context context, String ip, String pin, Network selected, JSONObject binding) throws Exception {
        this.ip = ip;
        this.binding = binding;
        manager = context.getSystemService(ConnectivityManager.class);
        network = selected == null ? findWifi() : selected;
        checkLink();
        if (!pin.matches("[0-9a-f]{64}")) throw new SecurityException();
        byte[] expected = new byte[32];
        for (int n=0;n<32;n++) expected[n] = (byte)Integer.parseInt(pin.substring(n*2,n*2+2),16);
        SSLContext ssl = SSLContext.getInstance("TLS");
        ssl.init(null,new TrustManager[]{new X509TrustManager() {
            public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
            public void checkClientTrusted(X509Certificate[] chain, String auth) throws CertificateException {
                throw new CertificateException();
            }
            public void checkServerTrusted(X509Certificate[] chain, String auth) throws CertificateException {
                if (chain == null || chain.length != 1) throw new CertificateException();
                X509Certificate leaf = chain[0];
                leaf.checkValidity();
                try {
                    if (!MessageDigest.isEqual(expected,MessageDigest.getInstance("SHA-256").digest(leaf.getEncoded())))
                        throw new CertificateException();
                    leaf.verify(leaf.getPublicKey());
                } catch (GeneralSecurityException ex) { throw new CertificateException(ex); }
            }
        }}, null);
        tls = ssl.getSocketFactory();
    }

    // A LAN without Internet may stay connected while cellular is Android's default.
    // Bind only to a directly connected Wi-Fi network, then recheck before every POST.
    private Network findWifi() {
        Network active = manager.getActiveNetwork();
        if (matches(active)) return active;
        for (Network candidate : manager.getAllNetworks()) if (matches(candidate)) return candidate;
        return null;
    }
    private boolean matches(Network candidate) {
        byte[] target = Policy.address(ip);
        if (candidate != null) {
            NetworkCapabilities caps = manager.getNetworkCapabilities(candidate);
            LinkProperties props = manager.getLinkProperties(candidate);
            if (caps != null && props != null && caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)) {
                for (LinkAddress address : props.getLinkAddresses()) {
                    if (Policy.local(address.getAddress().getAddress(),target,address.getPrefixLength())) return true;
                }
            }
        }
        return false;
    }
    private void checkLink() throws IOException {
        if (!matches(network)) throw new IOException();
    }

    static class Rejected extends Exception { final int status; Rejected(int status) { this.status = status; } }

    private JSONObject call(String action, JSONObject payload) throws Exception {
        checkLink();
        URL destination = new URL("https",ip,18867,"/phone-sms/"+action);
        HttpsURLConnection connection = (HttpsURLConnection)network.openConnection(destination, java.net.Proxy.NO_PROXY);
        try {
            connection.setSSLSocketFactory(tls); // Keep Android's hostname / IP SAN verifier.
            connection.setInstanceFollowRedirects(false);
            connection.setUseCaches(false);
            connection.setConnectTimeout(3500);
            connection.setReadTimeout(4500);
            connection.setRequestMethod("POST");
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type","application/json");
            connection.setRequestProperty("X-Stella-SMS","send-v1");
            connection.setRequestProperty("Connection","close");
            if (binding != null) {
                connection.setRequestProperty("X-Stella-Device",binding.getString("device"));
                connection.setRequestProperty("X-Stella-Workspace",binding.getString("workspace"));
                connection.setRequestProperty("X-Stella-SMS-Token",binding.getString("token"));
            }
            byte[] bytes = payload.toString().getBytes(StandardCharsets.UTF_8);
            connection.setFixedLengthStreamingMode(bytes.length);
            try (OutputStream out = connection.getOutputStream()) { out.write(bytes); }
            int code = connection.getResponseCode();
            if (code != 200) throw new Rejected(code);
            try (InputStream input = connection.getInputStream()) {
                ByteArrayOutputStream buffer = new ByteArrayOutputStream();
                byte[] block = new byte[1024];
                int n;
                while ((n=input.read(block)) != -1) {
                    if (n+buffer.size()>4096) throw new SecurityException();
                    buffer.write(block,0,n);
                }
                JSONObject result = new JSONObject(buffer.toString("UTF-8"));
                if (binding != null && !(binding.getString("device").equals(result.getString("device")) &&
                    binding.getString("workspace").equals(result.getString("workspace")))) throw new SecurityException();
                return result;
            }
        } finally { connection.disconnect(); }
    }

    static JSONObject pair(Context context, String[] ticket) throws Exception {
        LocalClient client = new LocalClient(context,ticket[1],ticket[2],null,null);
        JSONObject result = client.call("pair",new JSONObject().put("token",ticket[3]));
        if (!result.getString("workspace").matches("[0-9a-f]{32}") ||
            !result.getString("device").matches("[0-9a-f]{32}") ||
            !result.getString("token").matches("[A-Za-z0-9_-]{43}")) throw new SecurityException();
        LocalClient paired = new LocalClient(context,ticket[1],ticket[2],client.network,result);
        if (!paired.call("test",new JSONObject()).getBoolean("test")) throw new SecurityException();
        return result.put("ip",ticket[1]).put("pin",ticket[2]);
    }

    void send(JSONObject item) throws Exception {
        JSONObject reply = call("send",item);
        if (!item.getString("id").equals(reply.getString("id")) ||
            !reply.getString("receipt").matches("[0-9a-f]{32}")) throw new SecurityException();
    }
}
