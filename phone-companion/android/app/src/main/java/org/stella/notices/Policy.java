package org.stella.notices;

import java.text.Normalizer;
import java.util.regex.Pattern;

final class Policy {
    static String backgroundHelp(String brand) {
        String name = brand.toLowerCase(java.util.Locale.ROOT);
        if (name.equals("xiaomi") || name.equals("redmi") || name.equals("poco"))
            return "在设置里搜索「后台自启动」或「自启动」，允许 Stella 短信助手。仍有延迟时，再看助手的省电策略。";
        if (name.equals("honor") || name.equals("huawei"))
            return "在设置里搜索「应用启动管理」，找到 Stella 短信助手。若后台受限，选「手动管理」，允许自启动和后台活动。";
        if (name.equals("oppo") || name.equals("realme") || name.equals("oneplus"))
            return "在 Stella 短信助手的「耗电管理」里允许后台活动。重启后收不到时，在设置里搜索「自启动」。";
        if (name.equals("vivo") || name.equals("iqoo"))
            return "在设置里搜索「自启动」，允许 Stella 短信助手。锁屏有延迟时，再检查助手的「后台耗电管理」。";
        return "在应用设置的电池或后台用量选项中，检查助手是否受限。";
    }

    private static final Pattern SECRET = Pattern.compile(
        "验证码|校验码|动态码|登录码|短信密码|一次性密码|口令|授权码|verificationcode|otp|切勿泄露|请勿转发",
        Pattern.CASE_INSENSITIVE);
    // Previously sealed items must keep their original wire format and receipt ID.
    private static final Pattern OLD_SOURCE = Pattern.compile("法院|法庭|12368|仲裁委|检察院|人民调解");
    private static final Pattern OLD_SUBJECT = Pattern.compile(
        "开庭|送达|案件|立案|缴费|执行|调解|传票|举证|审理|裁决|应诉|庭审|诉讼|保全|受理|排期|退费|文书|阅卷|补正|裁判");

    // Mirrors judicial_sms_parsing.judicial_text_score. Cross-runtime tests check the vocabulary.
    private static final Pattern INSTITUTION = Pattern.compile(
        "人民法院|法院|仲裁委员会|仲裁院|人民法庭|12368|人民法院在线服务|中国审判流程信息公开网|电子送达平台|案件管理平台");
    private static final Pattern EVENT = Pattern.compile(
        "开庭|庭询|听证|询问|谈话|送达|传票|立案|受理|举证|答辩|补正|判决书|裁定书|调解书|上诉|异议|复议|缴费|诉讼费|仲裁费|保全|执行|案件|案号|债权人会议");
    private static final Pattern CASE = Pattern.compile(
        "[（(][\\s\\p{Z}]*\\p{Nd}{4}[\\s\\p{Z}]*[）)][\\s\\p{Z}]*[\\u4e00-\\u9fffA-Za-z0-9第#\\-\\s\\p{Z}]{1,70}?号");
    private static final Pattern MEETING = Pattern.compile("管理人|投票表决|破产|重整");
    private static final Pattern SPACES = Pattern.compile("[\\s\\p{Z}]+");
    private static final Pattern HIDDEN = Pattern.compile("[\\s\\p{Z}\\p{Cf}]+");
    private static final Pattern CONTROL = Pattern.compile("[\\x00-\\x1f]");

    private static boolean judicial(String body) {
        int score = INSTITUTION.matcher(body).find() ? 45 : 0;
        if (EVENT.matcher(body).find()) score += 30;
        String compact = SPACES.matcher(body).replaceAll("");
        boolean meeting=compact.contains("债权人会议") && MEETING.matcher(compact).find();
        if (meeting) score += 45;
        if (CASE.matcher(body).find()) score += 25;
        return score > 45 || (score==45 && (meeting || INSTITUTION.matcher(body.replace("12368"," ")).find()));
    }
    private static boolean secret(String text) {
        return SECRET.matcher(HIDDEN.matcher(Normalizer.normalize(text, Normalizer.Form.NFKC)).replaceAll("")).find();
    }
    static boolean legacy(String sender,String body) {
        return "12368".equals(sender) && !secret(body+sender) && OLD_SOURCE.matcher(body).find()
            && OLD_SUBJECT.matcher(body).find() && body.length()>=5 && body.length()<=8192 && body.indexOf('\0')<0;
    }
    static String notice(String sender,String body) {
        if (body==null || sender==null || sender.trim().isEmpty() || sender.length()>64 ||
            CONTROL.matcher(sender).find()) return null;
        String original = body.trim();
        if (original.length()<5 || original.length()>8192 || body.indexOf('\0')>=0 ||
            secret(original+sender.trim()) || !judicial(original)) return null;
        return original;
    }

    // Called only with the segments of one protected system SMS broadcast. Never join across events.
    static String notice(String[] senders, String[] parts) {
        if (senders.length != parts.length || parts.length == 0 || parts.length > 32) return null;
        StringBuilder text = new StringBuilder();
        for (int i = 0; i < parts.length; i++) {
            if (senders[i]==null || !senders[i].equals(senders[0]) || parts[i]==null || parts[i].isEmpty()) return null;
            text.append(parts[i]);
        }
        return notice(senders[0],text.toString());
    }

    static byte[] address(String ip) {
        String[] octets = ip.split("\\.",-1);
        if (octets.length != 4) throw new IllegalArgumentException();
        byte[] bytes = new byte[4];
        for (int n=0;n<4;n++) {
            if (!octets[n].matches("0|[1-9][0-9]{0,2}") || Integer.parseInt(octets[n]) > 255)
                throw new IllegalArgumentException();
            bytes[n] = (byte)Integer.parseInt(octets[n]);
        }
        if (!ip.startsWith("10.") && !ip.startsWith("192.168.") &&
            !(ip.startsWith("172.") && bytes[1] >= 16 && bytes[1] <= 31)) throw new IllegalArgumentException();
        return bytes;
    }

    static boolean sameDelivery(long delta,long firstSent,long secondSent) {
        if (delta<0 || delta>120000) return false;
        return firstSent<=0 || secondSent<=0 || firstSent/1000==secondSent/1000;
    }

    static String[] decode(String value) {
        String[] fields = value.split("\\|",-1);
        if (fields.length != 3 || !"STELLA-SMS-1".equals(fields[0]) ||
            !fields[1].matches("[A-Za-z0-9_-]{48}") || !fields[2].matches("[A-Za-z0-9_-]{43}"))
            throw new IllegalArgumentException();
        byte[] packed = java.util.Base64.getUrlDecoder().decode(fields[1]);
        String ip = (packed[0]&255)+"."+(packed[1]&255)+"."+(packed[2]&255)+"."+(packed[3]&255);
        address(ip);
        StringBuilder pin = new StringBuilder();
        for (int i=4;i<36;i++) pin.append(String.format(java.util.Locale.ROOT,"%02x",packed[i]&255));
        return new String[]{fields[0],ip,pin.toString(),fields[2]};
    }

    static boolean local(byte[] here, byte[] there, int prefix) {
        if (here.length!=4 || there.length!=4 || prefix<1 || prefix>30) return false;
        int delta = 0;
        for (int i=0;i<4;i++) delta = (delta<<8) | ((here[i]^there[i]) & 255);
        return delta!=0 && (delta >>> (32-prefix))==0;
    }
}
