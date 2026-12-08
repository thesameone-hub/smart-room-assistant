// Write /etc/cgdn1-dashboard/auth.json from stdin credentials without echoing or argv secrets.
import { chmod, lsdir, open, rename, stat, unlink, writefile } from 'fs';
import { AUTH_CONFIG_PATH, DEFAULT_ITERATIONS, MIN_ITERATIONS, MAX_ITERATIONS, SESSION_DIR, derive_hash, random_hex } from './auth.uc';

function read_line_stdin() {
    const f = open('/dev/stdin', 'r');
    if (!f) return null;
    let buf = '';
    for (let i = 0; i < 256; i++) {
        const ch = f.read(1);
        if (type(ch) != 'string' || length(ch) == 0) break;
        if (ch == '\n') break;
        buf += ch;
    }
    f.close();
    return buf;
}

function purge_sessions(dir) {
    const entries = lsdir(dir);
    if (!entries) return;
    for (let name in entries) {
        if (name == '.' || name == '..') continue;
        unlink(dir + '/' + name);
    }
}

function main() {
    const username = getenv('CGDN1_AUTH_USER') || 'admin';
    if (!match(username, /^[A-Za-z0-9_.-]{1,64}$/)) {
        warn('Invalid username.\n');
        exit(1);
        return;
    }
    const auth_path = getenv('CGDN1_AUTH_FILE') || AUTH_CONFIG_PATH;
    const sess_dir = getenv('CGDN1_SESSION_DIR') || SESSION_DIR;
    const iter_env = getenv('CGDN1_AUTH_ITERATIONS');
    const iterations = iter_env && match(iter_env, /^[0-9]+$/) ? int(iter_env) : DEFAULT_ITERATIONS;
    if (iterations < MIN_ITERATIONS || iterations > MAX_ITERATIONS) {
        warn('Invalid iteration count.\n');
        exit(1);
        return;
    }

    const st = stat(auth_path);
    if (st && st.type != 'file') {
        warn('Refusing non-regular auth file target.\n');
        exit(1);
        return;
    }

    const password = read_line_stdin();
    if (type(password) != 'string' || length(password) < 12 || length(password) > 128 || match(password, /[[:cntrl:]]/)) {
        warn('Password must be 12 to 128 printable characters.\n');
        exit(1);
        return;
    }

    const salt = random_hex(16);
    if (!salt) {
        warn('Failed to read entropy from /dev/urandom.\n');
        exit(1);
        return;
    }
    const hash = derive_hash(salt, password, iterations);
    const body = sprintf('%J', {
        version: 1,
        username,
        salt,
        iterations,
        hash,
    }) + '\n';
    const nonce = random_hex(6) || ('' + time());
    const tmp = auth_path + '.tmp.' + nonce;
    if (writefile(tmp, body) != length(body) || !chmod(tmp, 416 /* 0640 */) || !rename(tmp, auth_path)) {
        unlink(tmp);
        warn('Failed to write auth config atomically.\n');
        exit(1);
        return;
    }
    purge_sessions(sess_dir);
    exit(0);
}

if (type(ARGV) != 'array' || ARGV[0] != '--lib')
    main();
