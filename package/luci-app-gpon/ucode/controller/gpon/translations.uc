// luci.controller.gpon.translations — LuCI's translation catalogue (/cgi-bin/luci/admin/translations/<lang>), served from a
// cache in /tmp (MA5671A OpenWrt port, TASKS #466 item 2, W530, 2026-09-26). Mounted over luci-base's own action by
// /usr/share/luci/menu.d/luci-translations-cache.json (that file sorts after luci-base.json, so its "admin/translations/*"
// action is the one the dispatcher keeps).
// HISTORY: reverted 2026-09-26 (user, "A": keep standard LuCI until a STANDARD option is measured); RESTORED 2026-10-04 (user)
// after that option was measured: in-process LuCI (uhttpd-mod-ucode, W531) still costs 181.2 M instructions per ru request
// (−18 %), i.e. ~3.5-4 s on EVERY zh/ru page. /etc/init.d/luci_tr_prime fills the cache for luci.main.lang after boot.
//
// WHY: every LuCI page loads this script synchronously in the theme header (bootstrap and footstrap alike), and luci-base
// answers it by walking EVERY entry of every *.<lang>.lmo through a ucode callback (sprintf + %J + http.write per entry):
// 4,264 entries for ru, 4,233 for zh-cn in our image. Measured on the target's own ucode under qemu (instruction counts,
// port_scoping/PERF_466_LUCI_OMCID_W530.md §1): 219 M instructions for ru and 196 M for zh-cn against 40 M for en, the same
// request with an empty catalogue — the r569 unit loaded every ru/zh page ~4-5 s slower than in English, and every page
// paid it again (the response is no-cache, and uhttpd does not pass If-None-Match to a CGI, so no 304 is possible).
// The catalogue only changes when a *.lmo file does, so it is generated ONCE per (language, set of catalogue files) and
// every later request writes the cached bytes in one go: the request then costs what the English one does.
//
// THE OUTPUT IS luci-base's, BYTE FOR BYTE: the same catalogue selection (load_catalog/change_catalog as luci-base's
// action_translations does it), the same get_translations walk and the same '"%08x":%J,' per entry — only written once and
// kept. Checked offline against luci-base's own action (PERF_466 §1.4).
// CACHE: /tmp/luci-translations.<lang>.<key>.js, <key> = a hash of each matching catalogue's path, inode, mtime and size
// (dispatcher.uc's hash_filelist recipe), so installing, removing or upgrading an i18n package changes the key and the next
// request regenerates; older files of that language are deleted then. Written to a temp name and renamed, so a concurrent
// request never reads half a file. RAM: the size of the response (449 KB for ru, 237 KB for zh-cn), per language used.
// NOT CACHED (luci-base's own behaviour, generated per request): a language with no catalogue file (English: 'window.TR={};'),
// a language string that is not a plain tag (a–z, 0-9, '-', '_'; at most 9 characters, lmo.c's pattern buffer), and any
// failure to write the cache (a full /tmp) — nothing in this file can make the page fail where luci-base's action would not.
'use strict';

import { load_catalog, change_catalog, get_translations, hash } from 'luci.core';
import { glob, stat, open, rename, unlink, readfile } from 'fs';

const I18N_DIR = '/usr/lib/lua/luci/i18n';
const CACHE_PREFIX = '/tmp/luci-translations.';

function generate() {
	let parts = [ 'window.TR={' ];

	get_translations((key, val) => push(parts, sprintf('"%08x":%J,', key, val)));
	push(parts, '};');

	return join('', parts);
}

// the key of the catalogue files lmo_load_catalog() reads for `lang` (fnmatch "*.<lang>.lmo" in I18N_DIR); null = none
function catalogue_key(lang) {
	let h = 0x1b756362, n = 0;

	for (let path in glob(`${I18N_DIR}/*.${lang}.lmo`)) {
		let st = stat(path);

		if (st) {
			h = hash(sprintf('%s|%x|%x|%x', path, st.inode, st.mtime, st.size), h);
			n++;
		}
	}

	return n ? sprintf('%08x', h) : null;
}

function store(path, body) {
	let tmp = sprintf('%s.%d.tmp', path, clock()[1]);
	let fh = open(tmp, 'w', 0644);
	let ok = fh && fh.write(body) == length(body);

	if (fh)
		ok = fh.close() && ok;

	if (ok && rename(tmp, path))
		return true;

	unlink(tmp);

	return false;
}

return {
	action_translations: function(reqlang) {
		// luci-base's selection, unchanged (modules/luci-base/ucode/controller/admin/index.uc, action_translations)
		if (reqlang != null && reqlang != dispatcher.lang) {
			load_catalog(reqlang, I18N_DIR);
			change_catalog(reqlang);
		}

		http.prepare_content('application/javascript; charset=UTF-8');

		let lang = reqlang ?? dispatcher.lang;
		let key = (type(lang) == 'string' && length(lang) <= 9 && match(lang, /^[a-z0-9][a-z0-9_-]*$/))
			? catalogue_key(lang) : null;

		if (key == null) {
			http.write(generate());
			return;
		}

		let path = `${CACHE_PREFIX}${lang}.${key}.js`;
		let body = readfile(path);

		if (!length(body)) {
			body = generate();

			if (store(path, body))
				for (let old in glob(`${CACHE_PREFIX}${lang}.*.js`))
					if (old != path)
						unlink(old);
		}

		http.write(body);
	}
};
