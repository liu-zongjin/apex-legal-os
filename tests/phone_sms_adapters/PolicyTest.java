package org.stella.notices;

// No Android process, real phone or live messages needed.
public final class PolicyTest {
    static void require(boolean ok) { if (!ok) throw new AssertionError(); }
    public static void main(String[] args) throws Exception {
        if (args.length==1 && "--corpus".equals(args[0])) {
            var input = new java.io.BufferedReader(new java.io.InputStreamReader(System.in,"UTF-8"));
            for (String line; (line=input.readLine())!=null;) {
                String text=new String(java.util.Base64.getDecoder().decode(line),java.nio.charset.StandardCharsets.UTF_8);
                System.out.println(Policy.notice("1060000",text)==null ? "skip" : "keep");
            }
            return;
        }
        for (String brand:new String[]{"XIAOMI","Redmi","Honor","HUAWEI","vivo","iQOO","OnePlus","OPPO","realme","unknown"})
            require(Policy.backgroundHelp(brand).contains("助手"));
        require(Policy.backgroundHelp("Redmi").equals(Policy.backgroundHelp("Xiaomi")));
        require(Policy.backgroundHelp("iQOO").equals(Policy.backgroundHelp("Vivo")));
        for (int i=0;i<20;i++) {
            String text = "【模拟法院】案件开庭通知 "+i;
            require(text.equals(Policy.notice(new String[]{"12368","12368"},
                    new String[]{text.substring(0,5),text.substring(5)})));
            require(Policy.notice(new String[]{"12368","other"},new String[]{text,"私人信息"})==null);
            require(text.equals(Policy.notice(new String[]{"other"},new String[]{text})));
            require(Policy.notice(new String[]{"12368","12368"},new String[]{text+"验"," \u200b证码"})==null);
            require(Policy.notice(new String[]{"12368"},new String[]{text+"ＯＴＰ"})==null);
            require(Policy.notice(new String[]{"12368"},new String[]{"私信"})==null);
        }
        require(Policy.notice(new String[]{"12368"},new String[]{null})==null);
        for (String sender:new String[]{"12368","+8613800000000","10600000","Services"}) {
            for (String text:new String[]{"【模拟仲裁委员会】请查看仲裁通知","管理人通知召开债权人会议",
                    "（2026）粤01民初1号开庭通知","【电子送达平台】查收文书","【12368】案件已受理"})
                require(text.equals(Policy.notice(sender,text)));
            for (String text:new String[]{"查询案件进度","余额12368元","【模拟法院】验\u200b证码 123456",
                    "普通购物信息","【模拟仲裁院】动态码 123456","（2026）模拟123号"})
                require(Policy.notice(sender,text)==null);
        }
        require(Policy.notice("","【模拟法院】开庭通知")==null);
        require(Policy.notice("a\nb","【模拟法院】开庭通知")==null);
        require(Policy.legacy("12368","【模拟检察院】案件通知"));
        require(!Policy.legacy("10600","【模拟法院】案件通知"));
        require(Policy.sameDelivery(1000,10201,10000));
        require(Policy.sameDelivery(3000,0,999));
        require(!Policy.sameDelivery(1000,10201,11201));
        require(!Policy.sameDelivery(120001,0,0));
        String qr = "STELLA-SMS-1|wKgXCqurq6urq6urq6urq6urq6urq6urq6urq6urq6urq6ur|"+"x".repeat(43);
        String[] ticket = Policy.decode(qr);
        require(ticket[1].equals("192.168.23.10") && ticket[2].equals("ab".repeat(32)) && ticket[3].equals("x".repeat(43)));
        try { Policy.decode(qr.replace("wKgXCq","CAgICK")); throw new AssertionError(); }
        catch (IllegalArgumentException expected) { }
        for (String bad:new String[]{"8.8.8.8","127.0.0.1","172.32.0.1","10.0.00.1","10.1.1.1:443","10.1.1.1@attacker"}) {
            try { Policy.address(bad); throw new AssertionError(); }
            catch (IllegalArgumentException expected) { }
        }
        require(Policy.local(Policy.address("10.1.1.2"),Policy.address("10.1.1.3"),24));
        require(!Policy.local(Policy.address("10.1.1.2"),Policy.address("10.1.2.3"),24));
        require(!Policy.local(Policy.address("10.1.1.2"),Policy.address("10.1.1.2"),24));
        System.out.println("Android filter, message joining, private hosts and related network checks passed");
    }
}
