# Court and arbitration selector data

The selector reads `/api/court-directory/courts` from the current installation.
The local profile used for development contained 3,396 directory nodes at the
2026-11-29 check. A fresh profile currently seeds a much smaller directory,
mostly Guangdong; the selector does not manufacture missing courts or export a
user's directory into source files. Actual coverage is the installation's.

`frontend/apex-tribunal-arbitration.json` is a partial, source-dated compilation
of publicly identifiable arbitration bodies and selected branches, not a
complete or current national registry. It currently contains 266 names,
including 16 branches; 62 names rely on the 1999 Supreme People's Court list.
The official 1999 document does not establish their current status. Those and
other older entries show a verification notice, and removed or renamed historical
names are excluded when the change was established. Aliases assist search without
creating a second selectable entry. The published 285 figure for 2025 relates to
national arbitration committees and is not directly comparable to this mixed list.
Labor, rural land and other specialized arbitration bodies have not been
comprehensively cataloged.

Primary source links and source years are attached to each record in the JSON;
the picker shows the date and links to that record's source. These include:

- [Supreme People's Court historical list through May 1999](https://fgw.sh.gov.cn/cmsres/6d/6d7ba2fd18484209ad4c28041b9d01a8/62ffd9af991d321ebfbf3e334aca00e8.pdf)
- [Ministry of Justice public query](https://www.moj.gov.cn/pub/sfbgw/zwfw/zwfwzcfw/) and [national government service query](https://app.gjzwfw.gov.cn/jmopen/webapp/html5/sfbzcjgcx/index.html). The first indexed page exposed eight names and 285 records when checked; the other requires an interactive CAPTCHA. The complete result set was not obtained.
- [Hubei judicial department list, 2020](https://sft.hubei.gov.cn/bsfw/bmcxfw/zcwyh/202007/t20200721_2686399.shtml), [Xinjiang judicial department roster, 2024](https://sft.xinjiang.gov.cn/xjsft/gzyw/202408/27cc6eca47f44883a858755fa7e187d0.shtml), and [Xinjiang Production and Construction Corps branch roster, 2026](https://sfj.xjbt.gov.cn/c/2026-07-28/8495992.shtml).
- [Ministry of Justice legal-aid on-site list, 2024](https://www.12348.gov.cn/pub/12348/tz/202406/P020240729618149008543.pdf), and [Ministry of Justice public legal service commendation list, 2020](https://www.bjhr.gov.cn/zwgk/zfxxgkjg/qzfbmdh/qsfjdh/sfzdly/202009/P020240809580750415821.pdf).

Keep institution and branch records distinct, preserve original source dates,
verify current names and status against current registration or official rules,
and document additions and known omissions. The selector stores explicit custom
names in same-origin local browser storage, and shows existing local case and
letter options separately. Neither these names nor the user's court database is
included in the static catalog. Existing form save behavior is unchanged.
