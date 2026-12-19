"""Generates the n8n workflow JSON for the WWL Wowiz Daily automation."""
import json
import uuid

REPO = "tuskmelon2023-pixel/wwl-daily-mailer"
CRED = {
    "anthropic": {"id": "UhVnOh8yYajDPlBw", "name": "Anthropic API Key"},
    "openai": {"id": "WCVIxfUYoqlKAxkV", "name": "OpenAI API Key"},
    "zoho": {"id": "gTRWOFbAOXwWTJnz", "name": "Zoho Campaigns WWL"},
    "github": {"id": "", "name": "GitHub WWL Mailer"},
    "smtp": {"id": "", "name": "Zoho SMTP social@tuskmelon.com"},
}

nodes, conns = [], {}
x = 0


def node(name, ntype, version, params, cred=None, extra=None, dy=0):
    global x
    n = {
        "id": str(uuid.uuid4()),
        "name": name,
        "type": ntype,
        "typeVersion": version,
        "position": [x, 300 + dy],
        "parameters": params,
    }
    if cred:
        n["credentials"] = cred
    if extra:
        n.update(extra)
    nodes.append(n)
    x += 240
    return name


def link(a, b, out=0):
    conns.setdefault(a, {"main": []})
    while len(conns[a]["main"]) <= out:
        conns[a]["main"].append([])
    conns[a]["main"][out].append({"node": b, "type": "main", "index": 0})


def code(name, js, mode="runOnceForAllItems", **kw):
    p = {"jsCode": js}
    if mode != "runOnceForAllItems":
        p["mode"] = mode
    return node(name, "n8n-nodes-base.code", 2, p, **kw)


def http(name, method, url, *, auth=None, json_body=None, query=None, headers=None,
         response="json", timeout=300000, batch=None, never_error=False, retry=False, **kw):
    p = {"method": method, "url": url, "options": {"timeout": timeout}}
    cred = None
    if auth == "anthropic":
        p.update(authentication="genericCredentialType", genericAuthType="httpHeaderAuth")
        cred = {"httpHeaderAuth": CRED["anthropic"]}
    elif auth == "openai":
        p.update(authentication="genericCredentialType", genericAuthType="httpHeaderAuth")
        cred = {"httpHeaderAuth": CRED["openai"]}
    elif auth == "github":
        p.update(authentication="genericCredentialType", genericAuthType="httpHeaderAuth")
        cred = {"httpHeaderAuth": CRED["github"]}
    elif auth == "zoho":
        p.update(authentication="genericCredentialType", genericAuthType="oAuth2Api")
        cred = {"oAuth2Api": CRED["zoho"]}
    if headers:
        p["sendHeaders"] = True
        p["headerParameters"] = {"parameters": [{"name": k, "value": v} for k, v in headers.items()]}
    if query:
        p["sendQuery"] = True
        p["queryParameters"] = {"parameters": [{"name": k, "value": v} for k, v in query.items()]}
    if json_body:
        p["sendBody"] = True
        p["specifyBody"] = "json"
        p["jsonBody"] = json_body
    if response == "file":
        p["options"]["response"] = {"response": {"responseFormat": "file"}}
    elif response == "text":
        p["options"]["response"] = {"response": {"responseFormat": "text"}}
    if never_error:
        p["options"].setdefault("response", {"response": {}})
        p["options"]["response"]["response"]["neverError"] = True
        p["options"]["response"]["response"]["fullResponse"] = True
    if batch:
        p["options"]["batching"] = {"batch": {"batchSize": 1, "batchInterval": batch}}
    extra = {}
    if retry:
        extra.update(retryOnFail=True, maxTries=5, waitBetweenTries=5000)
    return node(name, "n8n-nodes-base.httpRequest", 4.2, p, cred=cred, extra=extra or None, **kw)


js = lambda path: open(f"/home/claude/wwl-daily-mailer/n8n/js/{path}").read()

t1 = node("Weekdays 6 AM IST", "n8n-nodes-base.scheduleTrigger", 1.2,
          {"rule": {"interval": [{"field": "cronExpression", "expression": "0 6 * * 1-5"}]}})
x -= 240
t2 = node("Run manually (test)", "n8n-nodes-base.manualTrigger", 1, {}, dy=200)
cfg = code("Config", js("config.js"))
link(t1, cfg); link(t2, cfg)

log1 = http("Read rotation logs", "GET",
            f"https://api.github.com/repos/{REPO}/contents/state/rotation.json",
            auth="github", headers={"Accept": "application/vnd.github+json"}, never_error=True)
link(cfg, log1)
rq = code("Build research request", js("research_request.js"))
link(log1, rq)
res = http("Research (Claude + trusted-site search)", "POST", "https://api.anthropic.com/v1/messages",
           auth="anthropic", headers={"anthropic-version": "2023-06-01"},
           json_body="={{ JSON.stringify($json.body) }}", timeout=600000, retry=True)
link(rq, res)
pc = code("Check sources: trusted + last 24h", js("parse_candidates.js"))
link(res, pc)
vr = http("Verify facts (Claude fetches each source)", "POST", "https://api.anthropic.com/v1/messages",
          auth="anthropic", headers={"anthropic-version": "2023-06-01"},
          json_body="={{ JSON.stringify($json.verifyBody) }}", timeout=600000, retry=True)
link(pc, vr)
av = code("Keep verified stories (stop if under 4)", js("apply_verification.js"))
link(vr, av)
cw = http("Write copy (Claude)", "POST", "https://api.anthropic.com/v1/messages",
          auth="anthropic", headers={"anthropic-version": "2023-06-01"},
          json_body="={{ JSON.stringify($json.copyBody) }}", timeout=600000, retry=True)
link(av, cw)
cc = code("Check copy + build files", js("check_copy.js"))
link(cw, cc)
img = http("Generate photos (OpenAI)", "POST", "https://api.openai.com/v1/images/generations",
           auth="openai", json_body="={{ JSON.stringify($json.imageBody) }}", timeout=600000,
           batch=500, retry=True)
link(cc, img)
cf = code("Collect files for GitHub", js("collect_files.js"))
link(img, cf)
sha = http("Look up existing file", "GET",
           f"=https://api.github.com/repos/{REPO}/contents/{{{{ $json.path }}}}",
           auth="github", headers={"Accept": "application/vnd.github+json"}, never_error=True, batch=200)
link(cf, sha)
pb = code("Prepare upload", js("prepare_upload.js"))
link(sha, pb)
up = http("Upload to GitHub (ready.txt last)", "PUT",
          f"=https://api.github.com/repos/{REPO}/contents/{{{{ $json.path }}}}",
          auth="github", headers={"Accept": "application/vnd.github+json"},
          json_body="={{ JSON.stringify($json.body) }}", batch=1500, retry=True)
link(pb, up)
one = code("Continue once", "return [{ json: { uploaded: $input.all().length } }];")
link(up, one)
wt = node("Wait for GitHub render", "n8n-nodes-base.wait", 1.1, {"amount": 120, "unit": "seconds"})
link(one, wt)
mf = http("Fetch manifest from Pages", "GET",
          "=https://tuskmelon2023-pixel.github.io/wwl-daily-mailer/{{ $('Config').first().json.date }}/manifest.json?t={{ Date.now() }}",
          retry=True)
nodes[-1]["maxTries"] = 5
nodes[-1]["waitBetweenTries"] = 5000
link(wt, mf)
dl = code("List files to attach", js("list_attachments.js"))
link(mf, dl)
gf = http("Download slides + PDF", "GET", "={{ $json.url }}", response="file", retry=True)
link(dl, gf)
bd = code("Bundle attachments", js("bundle_attachments.js"))
link(gf, bd)
em = node("Email carousel to team", "n8n-nodes-base.emailSend", 2.1, {
    "fromEmail": "social@tuskmelon.com",
    "toEmail": "Manikandan@tuskmelon.com, nikhil@tuskmelon.com",
    "subject": "=WWL Daily Logistics Carousel - {{ $('Config').first().json.dateDMY }}",
    "emailFormat": "text",
    "text": "={{ $('Check copy + build files').first().json.emailText }}",
    "options": {"ccEmail": "Ashok@tuskmelon.com, Dharani@tuskmelon.com, Hariharan@tuskmelon.com",
                "attachments": "={{ $json.attachmentList }}"},
}, cred={"smtp": CRED["smtp"]})
link(bd, em)
ml = http("Zoho: get mailing lists", "GET", "https://campaigns.zoho.in/api/v1.1/getmailinglists",
          auth="zoho", query={"resfmt": "JSON", "range": "200"}, retry=True)
link(em, ml)
fl = code("Find list key", js("find_list.js"))
link(ml, fl)
cr = http("Zoho: create campaign", "POST", "https://campaigns.zoho.in/api/v1.1/createCampaign",
          auth="zoho", query={
              "resfmt": "JSON",
              "campaignname": "={{ $json.campaignName }}",
              "from_email": "digi.mktg@go2wwl.in",
              "from_name": "WWL Group",
              "subject": "={{ $json.subject }}",
              "content_url": "={{ $json.contentUrl }}",
              "list_details": "={{ $json.listDetails }}",
          })
link(fl, cr)
ck = code("Check campaign created", js("check_campaign.js"))
link(cr, ck)
sc = http("Zoho: schedule send (9:00 AM IST)", "POST", "https://campaigns.zoho.in/api/v1.1/sendcampaign",
          auth="zoho", query={
              "resfmt": "JSON",
              "isschedule": "true",
              "campaignkey": "={{ $json.campaignKey }}",
              "scheduleDate": "={{ $json.scheduleDate }}",
              "scheduleHour": "={{ $json.scheduleHour }}",
              "scheduleMinute": "={{ $json.scheduleMinute }}",
              "am_pm": "={{ $json.am_pm }}",
              "sendingTZ": "Asia/Kolkata",
          })
link(ck, sc)
dn = code("Done summary", js("done.js"))
link(sc, dn)

wf = {
    "name": "WWL Wowiz Daily - carousel + mailer",
    "nodes": nodes,
    "connections": conns,
    "settings": {"executionOrder": "v1", "timezone": "Asia/Kolkata", "saveManualExecutions": True},
}
json.dump(wf, open("/home/claude/wwl-daily-mailer/n8n/wwl_wowiz_daily.json", "w"), indent=1)
print(len(nodes), "nodes")
