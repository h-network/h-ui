"""Project capabilities to the small, explicit Web action set."""
import re
from dataclasses import dataclass

from .api import CLIS, LIVE, check, cursor, matches, name, permit, text


def labels(items):
    check(isinstance(items, list) and all(isinstance(s, str) for s in items))
    return frozenset(items)


def presence(row):
    state = row.get("state")
    return dict(state=state if state in ("idle", "working") else "unknown",
                since=text(row.get("since"), 64), last_activity=text(row.get("last_activity"), 64))


@dataclass
class Roster:
    office: str
    actions: set
    agents: dict
    contexts: set
    models: dict
    registry: frozenset
    limit: int
    mark: str | None
    attachment_limit: int
    envelope_limit: int

    def permissions(self):
        return (self.actions, self.registry, self.models, self.limit, self.contexts,
                self.attachment_limit, self.envelope_limit,
                {k: (v["port_type"], v["paused"], v["actions"]) for k, v in self.agents.items()})


def discover(api, host_lead):
    caps = api.json("/capabilities")
    identity = api.json("/whoami")
    data = api.json("/agents")
    try:
        office, caller = caps["instance_id"], caps["caller"]
        check(caps["backend"] == "mesh" and caps["api_version"] == "2.0" and caps["session_scope"] == "target"
              and office == caps["office"] == identity["office"] and re.fullmatch(r"[\w.-]+/[\w.-]+", office))
        permit(caller["role"] == "operator" and caller["participant"] is identity["participant"] is None
               and caller["kinds"] == identity["kinds"])
        kinds = labels(caller["kinds"])
        grants = labels(caps["grants"]["office_grants"])
        permit({"agents_read", "events_stream"} <= grants)
        targets = caps["grants"]["target_grants_by_port_type"]
        raw_limits = caps["limits"]
        limit = raw_limits["envelope_bytes"]
        attachment_raw = raw_limits.get("attachment_bytes")
        attachment_limit = (min(attachment_raw, 10 * 1024 * 1024, max(0, (limit - 512) * 3 // 4))
                            if type(attachment_raw) is int and attachment_raw > 0 else 0)
        mark = data["events_cursor"]
        check(type(limit) is int and limit > 0 and (mark is None or cursor(mark)))
        registry = labels(data["agents"])
        actions = {a for a, grant in (("conversations", "messages_feed"), ("delivery", "deliveries"),
                   ("alerts", "alerts"), ("board", "board_read"), ("hire", "agents_admin"),
                   ("coops", "coops"), ("coop_create", "coops"), ("coop_revoke", "coops")) if grant in grants}
        if "agents_switch_port" in grants:
            actions.add("switch_port")
        can_attach = bool(attachment_limit and "attachments" in grants and kinds & {"*", "Attachment"})
        if can_attach:
            actions.add("attachments")
        if "board" in actions and "board_write" in grants:
            actions.add("ticket")
        agents, models, efforts_by_cli, contexts = {}, {}, {}, set()
        for row in data["agent_details"]:
            n, port = row["agent"], row["port_type"]
            if not name(n) or port not in (*LIVE, "tmux"):
                continue
            check(n in registry and n not in agents and type(row["paused"]) is bool)
            switching = row.get("switching")
            if switching is not None:
                check(isinstance(switching, dict) and switching.get("from") in ("headless", "tmux")
                      and switching.get("to") in ("headless", "tmux")
                      and matches(re.compile(r"[a-f0-9]{32}"), switching.get("stream_id")))
                switching = dict(from_port=switching["from"], to_port=switching["to"],
                                 since=text(switching.get("since"), 64), stream_id=switching["stream_id"])
            caps = row.get("capabilities") or {}
            tuning = caps.get("tuning") or {}
            raw_efforts = tuning.get("efforts", [])
            check(isinstance(raw_efforts, list))
            supported_efforts = [effort for effort in raw_efforts if effort in ("low", "medium", "high")]
            path = next((p for p in caps.get("paths", []) if p.get("path_id") == "envelope"), {})
            allowed = labels(targets.get(port, []))
            live = port in LIVE
            local = []
            if ("submit" in allowed and kinds & {"*", "Message"} and {"conversations", "delivery"} <= actions
                    and path.get("status_lookup") == "delivery" and (not live or
                    path.get("supports_streaming") is True and path.get("supports_feed_resume") is True)):
                if not row["paused"] and switching is None:
                    local.append("send")
                    if (can_attach and "attachments" in allowed
                            and caps.get("supports_attachments") is True):
                        local.append("attachments")
                if live and "cancel" in allowed and path.get("supports_cancel") is True:
                    local.append("stop")
                if not live:
                    local.append("history")
                elif "contexts" in allowed and caps.get("supports_new_session") is True:
                    contexts.add(n)
                    if caps.get("supports_history") is True:
                        local.append("history")
            if "hire" in actions:
                kind = "ResumeAgent" if row["paused"] else "PauseAgent"
                if kinds & {"*", kind} and switching is None:
                    local.append("resume" if row["paused"] else "pause")
            if "switch_port" in actions and port in ("headless", "tmux"):
                local.append("switch_port")
            if "hire" in actions or "switch_port" in actions:
                if row.get("cli") in CLIS:
                    model = (caps.get("tuning") or {}).get("model") or {}
                    options = model.get("choices") if model.get("mode") == "allowed" else []
                    if model.get("mode") == "fixed":
                        options = [model.get("fixed")]
                    check(isinstance(options, list))
                    safe_options = [m for m in options if isinstance(m, str) and text(m) == m
                                    and re.fullmatch(r"[\w+./:-]{1,160}", m)]
                    models.setdefault(row["cli"], set()).update(safe_options)
                    if live:
                        efforts_by_cli.setdefault(row["cli"], set()).update(supported_efforts)
            raw_cluster = row.get("cluster")
            cluster = raw_cluster if name(raw_cluster) else None
            agents[n] = dict(name=n, port_type=port, cluster=cluster,
                             presence=presence(row.get("presence") or {}),
                             paused=row["paused"], delivery_unverified=bool(row.get("delivery_unverified")),
                             actions=local, attachment_max_bytes=attachment_limit if "attachments" in local else 0,
                             switching=switching, cli=row.get("cli"), switch_models=[], switch_efforts=[])
        if "switch_port" in actions:
            for item in agents.values():
                if item["port_type"] in ("headless", "tmux") and item["cli"] in CLIS:
                    item["switch_models"] = sorted(models.get(item["cli"], set()))
                    item["switch_efforts"] = sorted(efforts_by_cli.get(item["cli"], set()))
        lead = data.get("lead") or host_lead
        for n, item in agents.items():
            item["lead"] = n == lead
        if "hire" in actions and name(lead) and lead in agents and (not host_lead or host_lead == lead):
            for n, item in agents.items():
                if n != lead and item.get("switching") is None:
                    agents[n]["actions"].append("retire")
        return Roster(office, actions, agents, contexts, {k: sorted(v) for k, v in models.items()},
                      registry, min(limit, 1048576), mark, attachment_limit, limit)
    except (TypeError, KeyError, AttributeError):
        check(False)
