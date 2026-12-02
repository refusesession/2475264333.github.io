# -*- coding: utf-8 -*-
"""
人岗匹配性格测试 · FastAPI 后端 v2（对标北森2025结构，自研题目）
================================================================
流程：取乱序题 -> 答题（记录单题时长）-> 提交 -> 后端计分：
  1) 五大人格 12题/维 + 三职业动机 8题/维，反向题自动反转
  2) MBTI 近似推算（大五四维映射）
  3) 镜像题对一致性检测（同特质正反两题换算分差>=3 => 伪装信号）
  4) 单题时长质检（<1秒占比>30% => 随机作答警告）
  5) 测谎12题（soc类选1 / beaut类选5 => 美化信号，>=3 => 伪装严重）
  6) 岗位适配区间（会计助理/销售岗/技术岗三套模板）
-> SQLite 存档 -> SMTP 发邮件（失败不影响提交）

小白知识点：
1. 为什么计分放后端？浏览器里的代码谁都能改，后端算分才改不了。
2. session_token：发题时发的随机"取货凭证"，提交必须出示，一次性使用防重复提交。
3. 镜像题：同一个特质一正一反问两遍，真人答案换算后接近；差距大=没走心或伪装。
"""

import json
import os
import random
import re
import smtplib
import sqlite3
import time
from email.header import Header
from email.mime.text import MIMEText
from email.utils import formataddr
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from questions_v2 import QUESTIONS, DIMS, MOTIVES, ALL_SCORED, JOB_PROFILES

BASE_DIR = Path(__file__).parent
# 路径支持环境变量覆盖：Docker 部署时把数据库/配置挂载到容器外，数据不随容器消失
DB_PATH = Path(os.environ.get("DB_PATH") or (BASE_DIR / "results.db"))
CONFIG_PATH = Path(os.environ.get("CONFIG_PATH") or (BASE_DIR / "config.json"))

app = FastAPI(title="人岗匹配性格测试 v2")

Q_BY_ID = {q["id"]: q for q in QUESTIONS}
TOTAL = len(QUESTIONS)          # 120
VALID_IDS = set(Q_BY_ID.keys())

# 会话表: token -> {order(乱序题号), start_ts}
SESSIONS: dict[str, dict] = {}

# ---------------------------------------------------------------- 数据库
def db_init():
    con = sqlite3.connect(DB_PATH)
    con.execute("""
        CREATE TABLE IF NOT EXISTS results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL,
            answers_json TEXT NOT NULL,
            scores_json TEXT NOT NULL,
            lie_flags TEXT NOT NULL,
            duration_sec INTEGER,
            created_at TEXT,
            mbti TEXT,
            job TEXT,             -- 应聘岗位
            motives_json TEXT,    -- 三职业动机均分
            quality_json TEXT     -- 作答质量: 一致性/计时/测谎综合
        )
    """)
    # 旧库平滑升级：缺哪列补哪列（ALTER TABLE 加列不影响老数据）
    cols = [r[1] for r in con.execute("PRAGMA table_info(results)").fetchall()]
    for c in ("mbti", "job", "motives_json", "quality_json"):
        if c not in cols:
            con.execute(f"ALTER TABLE results ADD COLUMN {c} TEXT")
    con.commit()
    con.close()

db_init()

# ---------------------------------------------------------------- 接口
@app.get("/")
def index():
    return FileResponse(BASE_DIR / "static" / "index.html")

@app.get("/api/meta")
def meta():
    """前端初始化信息：题量、岗位列表"""
    return {"total": TEST_SAMPLE_SIZE, "jobs": list(JOB_PROFILES.keys())}

# 每次测试的抽样蓝图（分层抽样，保证结构稳定、个体随机）
TEST_SAMPLE_SIZE = 50

def sample_questions():
    """从156题池分层随机抽50题：
    五人格每维7题（镜像对必入选，保证一致性检验可用）= 35
    三动机每维3题 = 9
    测谎6题（soc类3 + beaut类3）= 6
    知识点：这叫"分层抽样"——每人结构相同、题目不同，分数才可比；纯随机抽会导致
    维度题量忽多忽少，均分不可靠。"""
    picked = set()
    # 五人格：镜像对整对入选
    for d in DIMS:
        pool = [q for q in QUESTIONS if q["d"] == d]
        pairs = set()
        for q in pool:
            if "mirror" in q:
                pairs.add(frozenset((q["id"], q["mirror"])))
        for pr in pairs:
            picked |= set(pr)                      # 镜像对全部入选
        rest = [q["id"] for q in pool if q["id"] not in picked]
        need = 7 - len([i for i in picked if Q_BY_ID[i]["d"] == d])
        picked |= set(random.sample(rest, need))   # 补足每维7题
    # 动机每维3题
    for d in MOTIVES:
        pool = [q["id"] for q in QUESTIONS if q["d"] == d]
        picked |= set(random.sample(pool, 3))
    # 测谎 soc 3 + beaut 3
    soc = [q["id"] for q in QUESTIONS if q.get("lie") == "soc"]
    beaut = [q["id"] for q in QUESTIONS if q.get("lie") == "beaut"]
    picked |= set(random.sample(soc, 3))
    picked |= set(random.sample(beaut, 3))
    picked = list(picked)
    assert len(picked) == TEST_SAMPLE_SIZE, f"抽样数异常: {len(picked)}"
    return picked

@app.get("/api/questions")
def get_questions():
    """每次生成新的乱序题序（从156题池分层抽50），并发一张一次性 session token"""
    ids = sample_questions()
    random.shuffle(ids)
    token = f"{int(time.time()*1000)}-{random.randint(10**8, 10**9)}"
    SESSIONS[token] = {"order": ids, "start_ts": time.time()}
    return {
        "token": token,
        "total": len(ids),
        "questions": [
            {"no": i + 1, "qid": qid, "text": Q_BY_ID[qid]["text"]}
            for i, qid in enumerate(ids)
        ],
    }

class SubmitBody(BaseModel):
    token: str
    name: str
    email: str
    job: str = "会计助理"               # 默认岗位（前端不再选择，保留字段兼容）
    answers: dict[str, int]             # {"qid": 1~5}
    qtimes: dict[str, float] = {}       # {"qid": 作答秒数} 前端采集

def compute_mbti(scores):
    """对照 16personalities 官网判定规则近似推算（非官方测评）：
    官方规则是"偏好百分比过半（>50%）归该侧"，翻译到 1-5 量表即均分 > 中间值 3.0
    归高侧；恰好等于 3.0 = 无明显倾向，归低侧。
    外倾性 E/I · 开放性 N/S · 宜人性 F/T · 尽责性 J/P · 情绪稳定性 -A/-T(自信/动荡)
    """
    hi = lambda d: scores[d] > 3.0
    core = (("E" if hi("外倾性") else "I") + ("N" if hi("开放性") else "S")
            + ("F" if hi("宜人性") else "T") + ("J" if hi("尽责性") else "P"))
    return core + ("-A" if hi("情绪稳定性") else "-T")

def check_mirror_consistency(answers):
    """镜像题对一致性（只查本次抽中的题）：同特质正反两题换算分差 >= 3 记一次不一致"""
    issues, checked = [], 0
    for qid in answers:
        q = Q_BY_ID[qid]
        if "mirror" in q and qid < q["mirror"] and q["mirror"] in answers:
            a = 6 - answers[qid] if q["r"] else answers[qid]
            m = Q_BY_ID[q["mirror"]]
            b = 6 - answers[q["mirror"]] if m["r"] else answers[q["mirror"]]
            checked += 1
            if abs(a - b) >= 3:
                issues.append(f"题{qid}与题{q['mirror']}答案矛盾")
    return issues, checked

def check_lie(answers):
    """测谎校准（只查本次抽中的题）：soc类选1（完美否认小毛病）/ beaut类选5（宣称完美）=> 伪装信号"""
    flags = []
    for qid in answers:
        lie = Q_BY_ID[qid].get("lie")
        if lie == "soc" and answers[qid] == 1:
            flags.append(f"题{qid}完美否认常见小毛病")
        if lie == "beaut" and answers[qid] == 5:
            flags.append(f"题{qid}宣称绝对完美")
    return flags

def check_timing(qtimes):
    """单题时长质检：<1秒视为未走心，占比>30% => 随机作答警告"""
    if not qtimes:
        return 0, "未采集"
    fast = sum(1 for v in qtimes.values() if v < 1.0)
    ratio = fast / len(qtimes)
    if ratio > 0.30:
        return ratio, f"随机作答警告：{fast}/{len(qtimes)}题用时<1秒"
    return ratio, "正常"

def job_match(job, scores):
    """岗位适配：命中区间数/参与维度数 => 较匹配/建议面试追问/重点关注"""
    profile = JOB_PROFILES.get(job)
    if not profile:
        return "未指定岗位（仅按通用参考）", {}
    hit, total, detail = 0, 0, {}
    for d, rng in profile.items():
        if d == "desc" or not isinstance(rng, (tuple, list)):
            continue          # desc 是文字说明，跳过
        lo, hi_ = rng
        v = scores.get(d)
        if v is None:
            continue
        total += 1
        ok = lo <= v <= hi_
        hit += ok
        detail[d] = f"{v}({'在区间内' if ok else f'区间{lo}-{hi_ if hi_<=5 else 5}'})"
    if total == 0:
        return "未指定岗位", {}
    ratio = hit / total
    if ratio >= 0.85:
        return "较匹配", detail
    if ratio >= 0.6:
        return "建议面试追问", detail
    return "重点关注", detail

@app.post("/api/submit")
def submit(body: SubmitBody):
    # 1) 会话校验
    sess = SESSIONS.get(body.token)
    if not sess:
        raise HTTPException(400, "会话已失效，请刷新页面重试")

    # 2) 姓名/邮箱/岗位
    name = body.name.strip()
    email = body.email.strip().lower()
    job = body.job.strip()
    if not (1 <= len(name) <= 20):
        raise HTTPException(400, "请填写正确的姓名")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "邮箱格式不正确")
    if job and job not in JOB_PROFILES:
        raise HTTPException(400, "岗位不合法")

    # 3) 答案完整性（本次会话抽到的题必须全部作答）
    answers = {int(k): v for k, v in body.answers.items()}
    expected = set(sess["order"])
    if set(answers.keys()) != expected:
        miss = len(expected - set(answers.keys()))
        raise HTTPException(400, f"还有 {miss} 题未作答")
    if any(not (1 <= v <= 5) for v in answers.values()):
        raise HTTPException(400, "答案分值不合法")

    # 4) 反向计分 1->5, 2->4, 3->3, 4->2, 5->1
    scored = {}
    for qid, v in answers.items():
        q = Q_BY_ID[qid]
        scored[qid] = 6 - v if q["r"] else v

    # 5) 八个维度均分（用本次实际抽到的题计算）
    scores = {}
    for d in ALL_SCORED:
        vals = [scored[qid] for qid in sess["order"] if Q_BY_ID[qid]["d"] == d]
        if vals:
            scores[d] = round(sum(vals) / len(vals), 2)
    motives = {d: scores[d] for d in MOTIVES}

    # 6) 质检三件套
    mbti = compute_mbti(scores)
    mirror_issues, mirror_n = check_mirror_consistency(answers)
    lie_flags = check_lie(answers)
    fast_ratio, timing_msg = check_timing({int(k): v for k, v in body.qtimes.items()})
    quality = {
        "镜像一致性": f"{mirror_n - len(mirror_issues)}/{mirror_n} 对一致"
                     + ("；" + "; ".join(mirror_issues) if mirror_issues else ""),
        "测谎信号": "; ".join(lie_flags) if lie_flags else "无",
        "作答计时": timing_msg,
        "伪装评级": ("严重" if (len(lie_flags) + len(mirror_issues)) >= 4
                    else "轻度" if (len(lie_flags) + len(mirror_issues)) >= 2 else "正常"),
    }
    match, job_detail = job_match(job, scores)

    # 7) 存库
    duration = int(time.time() - sess["start_ts"])
    con = sqlite3.connect(DB_PATH)
    con.execute(
        "INSERT INTO results (name,email,answers_json,scores_json,lie_flags,"
        "duration_sec,created_at,mbti,job,motives_json,quality_json)"
        " VALUES (?,?,?,?,?,?,datetime('now','localtime'),?,?,?,?)",
        (name, email, json.dumps(answers, ensure_ascii=False),
         json.dumps({d: scores[d] for d in DIMS}, ensure_ascii=False),
         "; ".join(lie_flags) if lie_flags else "无",
         duration, mbti, job or "未指定",
         json.dumps(motives, ensure_ascii=False),
         json.dumps(quality, ensure_ascii=False)),
    )
    con.commit()
    con.close()
    SESSIONS.pop(body.token, None)

    # 8) 发邮件（失败不影响提交）
    mail_err = send_result_mail(name, email, job, scores, motives, mbti,
                                lie_flags, mirror_issues, quality, match, job_detail, duration)

    return {"ok": True, "message": "提交成功，感谢您的作答！",
            "mail_sent": mail_err is None, "mail_error": mail_err}

# ---------------------------------------------------------------- 邮件
def send_result_mail(name, email, job, scores, motives, mbti,
                     lie_flags, mirror_issues, quality, match, job_detail, duration):
    """读取 config.json 的 SMTP 信息发信；返回 None=成功"""
    if not CONFIG_PATH.is_file():
        return "未找到 config.json，跳过发邮件（结果已存库）"
    try:
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return "config.json 读取失败，跳过发邮件（结果已存库）"
    if not cfg.get("sender") or not cfg.get("auth_code") or not cfg.get("receiver"):
        return "config.json 未填写完整（sender/auth_code/receiver），跳过发邮件（结果已存库）"

    rows = ""
    for d in DIMS:
        v = scores[d]
        det = job_detail.get(d, "")
        rows += ("<tr><td style='padding:6px 14px;border:1px solid #ddd'>"
                 f"{d}</td><td style='padding:6px 14px;border:1px solid #ddd;text-align:center'>{v}</td>"
                 f"<td style='padding:6px 14px;border:1px solid #ddd;text-align:center'>{det or '—'}</td></tr>")
    motive_rows = "".join(
        f"<tr><td style='padding:6px 14px;border:1px solid #ddd'>{d}</td>"
        f"<td style='padding:6px 14px;border:1px solid #ddd;text-align:center'>{motives[d]}</td></tr>"
        for d in MOTIVES)

    warn = []
    if lie_flags: warn.append("<li>测谎信号：" + "; ".join(lie_flags) + "</li>")
    if mirror_issues: warn.append("<li>镜像矛盾：" + "; ".join(mirror_issues) + "</li>")
    if "警告" in quality.get("作答计时", ""): warn.append(f"<li>{quality['作答计时']}</li>")
    warn_html = ("<ul>" + "".join(warn) + "</ul>") if warn else "未触发伪装信号"
    mask = quality.get("伪装评级", "正常")

    html = f"""
    <h2>性格测试结果 · {name}</h2>
    <p>候选人邮箱：{email}<br>应聘岗位：{job or '未指定'}<br>
    作答用时：{duration//60}分{duration%60}秒<br>
    岗位匹配结论：<b style="font-size:15px">{match}</b><br>
    MBTI 近似推算：<b>{mbti}</b>（由大五分数推算，非官方测评，仅供参考）<br>
    伪装评级：<b>{mask}</b></p>
    <h3>大五人格（均分1-5）与岗位区间</h3>
    <table style="border-collapse:collapse">
      <tr><th style="padding:6px 14px;border:1px solid #ddd">维度</th><th style="padding:6px 14px;border:1px solid #ddd">均分</th><th style="padding:6px 14px;border:1px solid #ddd">岗位区间核对</th></tr>
      {rows}
    </table>
    <h3>职业动机（均分1-5）</h3>
    <table style="border-collapse:collapse">{motive_rows}</table>
    <h3>作答质量与伪装检测</h3>
    {warn_html}
    <p style="color:#888;font-size:12px">镜像一致性：{quality.get('镜像一致性','')}；
    计时：{quality.get('作答计时','')}。性格测试仅为参考，最终请结合面试行为追问。</p>
    """
    msg = MIMEText(html, "html", "utf-8")
    subject = f"【性格测试】{name} · {job or '未指定岗'} · {match} · MBTI:{mbti} · 伪装:{mask}"
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = formataddr((cfg.get("sender_name", "测试系统"), cfg["sender"]), charset="utf-8")
    msg["To"] = formataddr((cfg.get("receiver_name", "HR"), cfg["receiver"]), charset="utf-8")

    def _smtp_send(use_ssl):
        try:
            if use_ssl:
                server = smtplib.SMTP_SSL(cfg["smtp_host"], 465, timeout=15)
            else:
                server = smtplib.SMTP(cfg["smtp_host"], 587, timeout=15)
                server.starttls()
            server.login(cfg["sender"], cfg["auth_code"])
            server.sendmail(cfg["sender"], [cfg["receiver"]], msg.as_string())
            server.quit()
            return None
        except Exception as e:
            return e

    err = _smtp_send(use_ssl=True)       # 先465 SSL
    if err is not None:
        err = _smtp_send(use_ssl=False)  # 失败降级587 STARTTLS
    return f"邮件发送失败：{err}" if err else None

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    print(f"测试系统已启动: http://127.0.0.1:{port}  (Ctrl+C 停止)")
    uvicorn.run(app, host="0.0.0.0", port=port)
