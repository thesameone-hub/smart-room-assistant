import { open, popen, readfile, rename } from 'fs';
import { sha256 } from 'digest';

const NET_TOPIC = 'home/infra/network/status';
const ROUTERS_TOPIC = 'home/infra/routers/status';
const EVENT_TOPIC = 'home/infra/network/event';
const NOTIFY_TOPIC = 'cgdn1/notify/push';

const STATUS_TTL = 180;
const EVENT_TTL = 300;
const DEDUP_TTL = 86400;
const MAX_PAYLOAD = 512;
const MAX_SEEN_IDS = 64;
const STATE_DIR = '/tmp/cgdn1-net';
const STATE_FILE = STATE_DIR + '/state.json';

function load_json(path, limit) {
    const text = readfile(path, limit);
    if (text == null)
        return null;
    try {
        return json(text);
    } catch (e) {
        return null;
    }
}

function save_json(path, value) {
    const tmp = path + '.new';
    const f = open(tmp, 'w');
    if (!f)
        return false;
    f.write(sprintf('%J', value));
    f.close();
    rename(tmp, path);
    return true;
}

function read_cmd(cmd, limit) {
    const p = popen(cmd, 'r');
    if (!p)
        return [null, -1];
    const out = p.read(limit);
    const rc = p.close();
    return [out, rc];
}

function default_state() {
    return {
        initialized: false,
        fail_counts: {},
        link_states: {},
        prev_up_s: null,
        restarted_until: 0,
        prev_net_ts: null,
        prev_rx: null,
        prev_tx: null,
        seen_ids: {},
        last_notify_ts: {}
    };
}

function in_maint(epoch_s, tz_offset_s, start_min, end_min) {
    const local_sec = (int(epoch_s) + int(tz_offset_s)) % 86400;
    const mod = int(local_sec / 60);
    if (start_min <= end_min)
        return mod >= start_min && mod < end_min;
    return mod >= start_min || mod < end_min;
}

function round_num(val, scale) {
    if (val == null)
        return null;
    const n = int(val * scale + 0.5);
    return n / (scale * 1.0);
}

function probe_reach(ip, ports) {
    if (type(ip) != 'string' || !match(ip, /^[0-9]{1,3}(\.[0-9]{1,3}){3}$/))
        return [null, null];
    if (type(ports) == 'array') {
        const use_clock = type(clock) == 'function';
        for (let raw_port in ports) {
            const port = int(raw_port);
            if (port < 1 || port > 65535)
                continue;
            const t0 = use_clock ? clock(true) : null;
            const [, rc] = read_cmd(sprintf('timeout 1 nc %s %d </dev/null >/dev/null 2>&1', ip, port), 64);
            if (rc == 0) {
                let ms = 1;
                if (use_clock && t0) {
                    const t1 = clock(true);
                    if (t1) {
                        ms = (t1[0] - t0[0]) * 1000 + int((t1[1] - t0[1]) / 1000000);
                        if (ms < 0) ms = 0;
                    }
                }
                return [true, ms];
            }
        }
    }
    const [out, rc] = read_cmd(sprintf('ping -c 1 -W 1 %s 2>/dev/null', ip), 1024);
    if (rc != 0 || type(out) != 'string')
        return [false, null];
    const m = match(out, /min\/avg\/max = [0-9.]+\/([0-9.]+)\//);
    if (!m)
        return [true, 1];
    const ms = int(0 + m[1] + 0.5);
    return [true, ms >= 0 ? ms : 0];
}

function default_gw() {
    const [out, rc] = read_cmd('ip route show default 2>/dev/null', 512);
    if (rc != 0 || type(out) != 'string')
        return null;
    const m = match(out, /default via ([0-9]{1,3}(\.[0-9]{1,3}){3})/);
    return m ? m[1] : null;
}

function probe_dns(host, server) {
    if (type(host) != 'string' || !match(host, /^[A-Za-z0-9.-]{1,64}$/))
        return null;
    const srv = (type(server) == 'string' && match(server, /^[0-9]{1,3}(\.[0-9]{1,3}){3}$/))
        ? (' ' + server) : '';
    const [, rc] = read_cmd(sprintf('timeout 4 nslookup %s%s >/dev/null 2>&1', host, srv), 64);
    return rc == 0;
}

function read_uptime_s() {
    const raw = readfile('/proc/uptime', 128);
    if (type(raw) != 'string')
        return null;
    const m = match(trim(raw), /^([0-9]+)/);
    return m ? int(m[1]) : null;
}

function read_load_1m() {
    const raw = readfile('/proc/loadavg', 128);
    if (type(raw) != 'string')
        return null;
    const m = match(trim(raw), /^([0-9]+\.[0-9]+)/);
    if (!m)
        return null;
    return round_num(0 + m[1], 100);
}

function read_ram() {
    const raw = readfile('/proc/meminfo', 2048);
    if (type(raw) != 'string')
        return [null, null];
    let total_kb = null, avail_kb = null;
    for (let line in split(raw, "\n")) {
        let m = match(line, /^MemTotal:[ \t]+([0-9]+)/);
        if (m) total_kb = int(m[1]);
        m = match(line, /^MemAvailable:[ \t]+([0-9]+)/);
        if (m) avail_kb = int(m[1]);
    }
    if (!total_kb || avail_kb == null || total_kb <= 0)
        return [null, null];
    if (avail_kb > total_kb) avail_kb = total_kb;
    const pct = int(((total_kb - avail_kb) * 100.0 / total_kb) + 0.5);
    const mb = int(avail_kb / 1024);
    return [pct < 0 ? 0 : (pct > 100 ? 100 : pct), mb];
}

function read_temp_c() {
    let peak = null;
    for (let i = 0; i < 16; i++) {
        const raw = readfile(sprintf('/sys/class/thermal/thermal_zone%d/temp', i), 32);
        if (type(raw) != 'string')
            continue;
        const m = match(trim(raw), /^(-?[0-9]+)$/);
        if (!m)
            continue;
        const val = int(int(m[1]) / 1000);
        if (val >= 0 && val <= 150 && (peak == null || val > peak))
            peak = val;
    }
    return peak;
}

function read_net_bytes(iface) {
    const raw = readfile('/proc/net/dev', 8192);
    if (type(raw) != 'string')
        return [null, null];
    for (let line in split(raw, "\n")) {
        const idx = index(line, ':');
        if (idx < 0)
            continue;
        const name = trim(substr(line, 0, idx));
        if (name != iface)
            continue;
        const cols = split(trim(substr(line, idx + 1)), /[ \t]+/);
        if (length(cols) >= 9 && match(cols[0], /^[0-9]+$/) && match(cols[8], /^[0-9]+$/))
            return [int(cols[0]), int(cols[8])];
    }
    return [null, null];
}

function read_services(expected) {
    const [ps_out, rc] = read_cmd('ps w 2>/dev/null', 32768);
    if (rc != 0 || type(ps_out) != 'string')
        return [null, ''];
    let down = 0;
    for (let svc in expected) {
        if (index(ps_out, svc) < 0)
            down++;
    }
    return [down, ps_out];
}

function read_tailscale(ps_out) {
    const [out, rc] = read_cmd('timeout 3 tailscale status --json 2>/dev/null', 16384);
    if (rc == 0 && type(out) == 'string' && length(out) > 2) {
        try {
            const parsed = json(out);
            const backend = parsed.BackendState;
            const online = parsed.Self && parsed.Self.Online == true;
            if (backend == 'Running')
                return ['running', online];
            if (backend == 'NeedsLogin')
                return ['needs_login', false];
            if (backend == 'Stopped')
                return ['stopped', false];
        } catch (e) { /* fall through */ }
    }
    if (type(ps_out) == 'string' && index(ps_out, 'tailscaled') >= 0)
        return ['unavailable', false];
    return ['stopped', false];
}

function make_event_id(cat, target, kind, now) {
    return 'net-' + substr(cat, 0, 3) + '-' + substr(sha256(cat + ':' + target + ':' + kind + ':' + now), 0, 14);
}

function prune_seen(state, now) {
    for (let id in keys(state.seen_ids)) {
        if (state.seen_ids[id] <= now)
            delete state.seen_ids[id];
    }
}

function admit_id(state, id, now) {
    prune_seen(state, now);
    if (id in state.seen_ids)
        return false;
    while (length(keys(state.seen_ids)) >= MAX_SEEN_IDS) {
        let oldest_id = null, oldest_exp = null;
        for (let k in keys(state.seen_ids)) {
            if (oldest_exp == null || state.seen_ids[k] < oldest_exp) {
                oldest_id = k;
                oldest_exp = state.seen_ids[k];
            }
        }
        if (oldest_id == null) break;
        delete state.seen_ids[oldest_id];
    }
    state.seen_ids[id] = now + DEDUP_TTL;
    return true;
}

function emit(state, events, notifications, cfg, now, cat, target, kind, reason, title, text, ttl) {
    const ev_id = make_event_id(cat, target, kind, now);
    if (!admit_id(state, ev_id, now))
        return;
    push(events, { v: 1, ts: now, id: ev_id, src: 'net', cat, event: kind, target, reason });
    if (!(cat in cfg.notify_categories))
        return;
    const cd_key = cat + ':' + target;
    const prev = state.last_notify_ts[cd_key];
    if (prev != null && now - prev < cfg.notify_cooldown_seconds)
        return;
    state.last_notify_ts[cd_key] = now;
    push(notifications, {
        v: 1, ts: now, id: ev_id,
        title: substr(title, 0, 48), text: substr(text, 0, 180),
        ttl, urgent: false
    });
}

function eval_link(state, events, notifications, cfg, now, maint, key, ok, cat, label) {
    const prev = state.link_states[key] ?? 'unknown';
    if (ok == null) {
        state.link_states[key] = 'unknown';
        return ['unknown', state.fail_counts[key] ?? 0];
    }
    if (ok) {
        state.fail_counts[key] = 0;
        if (state.initialized && prev == 'down')
            emit(state, events, notifications, cfg, now, cat, key, 'recovered', 'probe_ok',
                 label + ' recovered', label + ' is reachable again.', 25);
        state.link_states[key] = 'ok';
        return ['ok', 0];
    }
    if (maint) {
        state.link_states[key] = 'maint';
        return ['maint', state.fail_counts[key] ?? 0];
    }
    const fails = (state.fail_counts[key] ?? 0) + 1;
    state.fail_counts[key] = fails;
    if (fails >= cfg.fail_threshold) {
        if (state.initialized && prev != 'down')
            emit(state, events, notifications, cfg, now, cat, key, 'down', 'consecutive_failures',
                 label + ' unreachable', sprintf('%s failed %d consecutive checks.', label, fails), 25);
        state.link_states[key] = 'down';
        return ['down', fails];
    }
    const next_state = (prev == 'ok' || prev == 'down') ? prev : 'ok';
    state.link_states[key] = next_state;
    return [next_state, fails];
}

let broker = null;
let broker_port = 1883;
let outbound_topics = {};

function mqtt_publish(topic, payload, retain, expiry) {
    if (!broker)
        return false;
    topic = outbound_topics[topic] ?? topic;
    if (type(topic) != 'string' || !match(topic, /^[A-Za-z0-9_-]+(\/[A-Za-z0-9_-]+){1,6}$/) || length(topic) > 128)
        return false;
    const wire = sprintf('%J', payload);
    if (length(wire) > MAX_PAYLOAD)
        return false;
    const rflag = retain ? '-r ' : '';
    const cmd = sprintf(
        'timeout 8 mosquitto_pub -h %s -p %d -V mqttv5 -q 1 %s-D publish message-expiry-interval %d -t %s -s >/dev/null 2>&1',
        broker, broker_port, rflag, int(expiry), topic
    );
    const p = popen(cmd, 'w');
    if (!p)
        return false;
    p.write(wire);
    return p.close() == 0;
}

function evaluate_sample(state, cfg, s) {
    const now = s.now;
    const maint = in_maint(now, cfg.tz_offset_s, cfg.maint_start_min, cfg.maint_end_min);
    const events = [];
    const notifications = [];

    const up_s = s.up_s;
    if (up_s != null) {
        const boot_ts = now - up_s;
        const boot_maint = in_maint(boot_ts, cfg.tz_offset_s, cfg.maint_start_min, cfg.maint_end_min);
        const mid_drop = state.initialized && state.prev_up_s != null && up_s < state.prev_up_s;
        const fresh_unplanned = !state.initialized && up_s < 300 && !boot_maint;
        if ((mid_drop && !maint && !boot_maint) || fresh_unplanned) {
            state.restarted_until = now + cfg.restart_hold_s;
            emit(state, events, notifications, cfg, now, 'restart', 'host', 'restarted', 'uptime_reset',
                 'Collector host restarted', 'Unexpected collector host restart outside maintenance.', 25);
        }
        state.prev_up_s = up_s;
    }
    const restarted = now < (state.restarted_until ?? 0);

    const load = s.load;
    const ram_pct = s.ram_pct, ram_mb = s.ram_mb, temp_c = s.temp_c;
    const rx_b = s.rx_b, tx_b = s.tx_b;
    let rx_kbs = null, tx_kbs = null;
    if (rx_b != null && tx_b != null && state.prev_net_ts != null && now > state.prev_net_ts &&
        state.prev_rx != null && state.prev_tx != null && rx_b >= state.prev_rx && tx_b >= state.prev_tx) {
        const dt = (now - state.prev_net_ts) * 1.0;
        rx_kbs = round_num((rx_b - state.prev_rx) / 1024.0 / dt, 10);
        tx_kbs = round_num((tx_b - state.prev_tx) / 1024.0 / dt, 10);
    }
    if (rx_b != null && tx_b != null) {
        state.prev_net_ts = now;
        state.prev_rx = rx_b;
        state.prev_tx = tx_b;
    }

    const svc_down = s.svc_down;
    const ts_state = s.ts_state, ts_online = s.ts_online, mqtt_ok = s.mqtt_ok;

    const [gw_st] = eval_link(state, events, notifications, cfg, now, maint, 'gw', s.gw_ok, 'internet', 'Gateway');
    const [inet_st] = eval_link(state, events, notifications, cfg, now, maint, 'inet', s.inet_ok, 'internet', 'Internet');
    const [dns_st] = eval_link(state, events, notifications, cfg, now, maint, 'dns', s.dns_ok, 'dns', 'DNS');

    const prev_ts_on = state.link_states['ts_on'];
    const cur_ts_on = ts_online ? 'ok' : ((ts_state == 'stopped' || ts_state == 'needs_login') ? 'down' : 'unknown');
    if (state.initialized && prev_ts_on == 'ok' && cur_ts_on == 'down')
        emit(state, events, notifications, cfg, now, 'tailscale', 'tailscale', 'down', ts_state,
             'Tailscale offline', 'Collector Tailscale is ' + ts_state + '.', 25);
    else if (state.initialized && prev_ts_on == 'down' && cur_ts_on == 'ok')
        emit(state, events, notifications, cfg, now, 'tailscale', 'tailscale', 'recovered', 'running',
             'Tailscale online', 'Collector Tailscale connection restored.', 25);
    state.link_states['ts_on'] = cur_ts_on;

    const prev_svc_down = int(state.link_states['svc_down'] ?? 0);
    if (state.initialized && svc_down > 0 && prev_svc_down == 0)
        emit(state, events, notifications, cfg, now, 'services', 'host', 'degraded', 'service_missing',
             'Router service down', sprintf('%d collector service(s) inactive.', svc_down), 25);
    else if (state.initialized && svc_down == 0 && prev_svc_down > 0)
        emit(state, events, notifications, cfg, now, 'services', 'host', 'recovered', 'all_running',
             'Router services ok', 'All monitored collector services are active.', 25);
    state.link_states['svc_down'] = svc_down;

    const total = length(s.routers);
    const r_st = ['unknown', 'unknown', 'unknown', 'unknown'];
    const r_ms = [null, null, null, null];
    const r_f = [0, 0, 0, 0];
    let online = 0, any_down = false, any_unknown = false;
    for (let i = 0; i < total; i++) {
        const [ok, ms] = s.routers[i];
        const tag = sprintf('r%d', i + 1);
        const item = cfg.routers?.[i];
        const label = type(item) == 'object' && type(item.label) == 'string' &&
                      match(item.label, /^[A-Za-z0-9 _.-]{1,24}$/) ? item.label : sprintf('Router %d', i + 1);
        const [st, fl] = eval_link(state, events, notifications, cfg, now, maint, tag, ok, 'routers', label);
        r_st[i] = st;
        r_ms[i] = st == 'ok' ? ms : null;
        r_f[i] = fl;
        if (st == 'ok') online++;
        else if (st == 'down') any_down = true;
        else if (st == 'unknown') any_unknown = true;
    }

    state.initialized = true;

    let net_err = null;
    if (gw_st == 'down' || inet_st == 'down' || dns_st == 'down' || svc_down > 0)
        net_err = 'partial';
    else if (gw_st == 'unknown' && inet_st == 'unknown' && dns_st == 'unknown')
        net_err = 'unavailable';

    const routers_err = any_down ? 'partial' : ((any_unknown && online == 0) ? 'unavailable' : null);

    const net_msg = {
        v: 1, ts: now, ttl: STATUS_TTL, src: 'net',
        gw: gw_st, inet: inet_st, dns: dns_st,
        ts_state, ts_online, mqtt: mqtt_ok ? 'ok' : 'degraded',
        up_s, load, ram_pct, ram_mb, temp_c,
        rx_kbs, tx_kbs, iface: cfg.iface,
        maint, restarted, svc_down, err: net_err
    };
    const routers_msg = {
        v: 1, ts: now, ttl: STATUS_TTL, src: 'routers',
        online, total,
        r1: r_st[0], r2: r_st[1], r3: r_st[2], r4: r_st[3],
        r1_ms: r_ms[0], r2_ms: r_ms[1], r3_ms: r_ms[2], r4_ms: r_ms[3],
        r1_f: r_f[0], r2_f: r_f[1], r3_f: r_f[2], r4_f: r_f[3],
        maint, err: routers_err
    };
    return { net_msg, routers_msg, events, notifications };
}

if (type(ARGV) == 'array' && ARGV[0] != '--lib') {
const mode = ARGV[0] ?? '--once';
const cfg_home = getenv('XDG_CONFIG_HOME') || '/etc/cgdn1-net';
const raw_cfg = load_json(cfg_home + '/targets.json', 8192);
if (type(raw_cfg) != 'object' || raw_cfg.enabled != true)
    exit(0);
broker = raw_cfg.broker;
broker_port = raw_cfg.broker_port;
outbound_topics = type(raw_cfg.topics) == 'object' ? raw_cfg.topics : {};
if (type(broker) != 'string' || !match(broker, /^[A-Za-z0-9][A-Za-z0-9.-]{0,127}$/) ||
    type(broker_port) != 'int' || broker_port < 1 || broker_port > 65535)
    exit(2);
if (raw_cfg.routers != null && (type(raw_cfg.routers) != 'array' || length(raw_cfg.routers) > 4))
    exit(2);

const cfg = {
    routers: raw_cfg.routers ?? [],
    gw: raw_cfg.gw ?? null,
    gw_ports: type(raw_cfg.gw_ports) == 'array' ? raw_cfg.gw_ports : [80, 53, 22],
    inet_target: raw_cfg.inet_target ?? null,
    inet_ports: type(raw_cfg.inet_ports) == 'array' ? raw_cfg.inet_ports : [443, 53],
    router_ports: type(raw_cfg.router_ports) == 'array' ? raw_cfg.router_ports : [22, 80],
    dns_host: raw_cfg.dns_host ?? null,
    dns_server: raw_cfg.dns_server ?? null,
    iface: (type(raw_cfg.iface) == 'string' && match(raw_cfg.iface, /^[A-Za-z0-9_.-]{1,16}$/)) ? raw_cfg.iface : 'local',
    services: type(raw_cfg.services) == 'array' && length(raw_cfg.services) <= 32 ? raw_cfg.services : [],
    tz_offset_s: type(raw_cfg.tz_offset_s) == 'int' ? raw_cfg.tz_offset_s : 0,
    maint_start_min: type(raw_cfg.maint_start_min) == 'int' ? raw_cfg.maint_start_min : 0,
    maint_end_min: type(raw_cfg.maint_end_min) == 'int' ? raw_cfg.maint_end_min : 0,
    fail_threshold: (type(raw_cfg.fail_threshold) == 'int' && raw_cfg.fail_threshold >= 1 && raw_cfg.fail_threshold <= 10) ? raw_cfg.fail_threshold : 3,
    poll_seconds: (type(raw_cfg.poll_seconds) == 'int' && raw_cfg.poll_seconds >= 20 && raw_cfg.poll_seconds <= 300) ? raw_cfg.poll_seconds : 60,
    notify_cooldown_seconds: type(raw_cfg.notify_cooldown_seconds) == 'int' ? raw_cfg.notify_cooldown_seconds : 900,
    restart_hold_s: type(raw_cfg.restart_hold_s) == 'int' ? raw_cfg.restart_hold_s : 1800,
    notify_categories: type(raw_cfg.notify_categories) == 'array' ? raw_cfg.notify_categories : [
        'routers', 'internet', 'dns', 'tailscale', 'restart', 'services'
    ]
};

const state = load_json(STATE_FILE, 65536) ?? default_state();

function cycle() {
    const now = time();
    const up_s = read_uptime_s();
    const load = read_load_1m();
    const [ram_pct, ram_mb] = read_ram();
    const temp_c = read_temp_c();
    const [rx_b, tx_b] = read_net_bytes(cfg.iface);
    const gw_ip = cfg.gw == 'auto' ? default_gw() : cfg.gw;
    const [gw_ok] = gw_ip ? probe_reach(gw_ip, cfg.gw_ports) : [null, null];
    const [inet_ok] = cfg.inet_target ? probe_reach(cfg.inet_target, cfg.inet_ports) : [null, null];
    const dns_ok = cfg.dns_host && cfg.dns_server ? probe_dns(cfg.dns_host, cfg.dns_server) : null;
    const [svc_down_raw, ps_out] = read_services(cfg.services);
    const svc_down = svc_down_raw ?? 0;
    const [ts_state, ts_online] = read_tailscale(ps_out);
    const mqtt_ok = type(ps_out) == 'string' && index(ps_out, 'mosquitto') >= 0;
    const routers = [];
    for (let i = 0; i < length(cfg.routers); i++) {
        const item = cfg.routers[i];
        if (type(item) == 'object' && item.local == true)
            push(routers, [true, 0]);
        else if (type(item) == 'object')
            push(routers, probe_reach(item.ip, type(item.ports) == 'array' ? item.ports : cfg.router_ports));
        else if (type(item) == 'string')
            push(routers, probe_reach(item, cfg.router_ports));
        else
            push(routers, [null, null]);
    }
    const res = evaluate_sample(state, cfg, {
        now, up_s, load, ram_pct, ram_mb, temp_c, rx_b, tx_b,
        gw_ok, inet_ok, dns_ok, svc_down, ts_state, ts_online, mqtt_ok, routers
    });
    save_json(STATE_FILE, state);

    let ok = mqtt_publish(NET_TOPIC, res.net_msg, true, STATUS_TTL);
    if (length(cfg.routers) > 0)
        ok = mqtt_publish(ROUTERS_TOPIC, res.routers_msg, true, STATUS_TTL) && ok;
    for (let ev in res.events)
        ok = mqtt_publish(EVENT_TOPIC, ev, false, EVENT_TTL) && ok;
    for (let note in res.notifications)
        ok = mqtt_publish(NOTIFY_TOPIC, note, false, note.ttl) && ok;
    return ok;
}

if (mode == '--once') {
    exit(cycle() ? 0 : 1);
} else if (mode == '--service') {
    while (true) {
        cycle();
        sleep(cfg.poll_seconds * 1000);
    }
} else {
    exit(2);
}
}
