/* SPDX-License-Identifier: GPL-2.0-only */
/* json.h — THE JSON reader of omci-utils-ng's C programs (W1091: the agent applet's ag_json.c reader, moved so OUR omcid reads
 * the persona library with the same code). A value is a span of the document's text; nothing is copied or allocated. PURE. */
#ifndef LIB_JSON_H
#define LIB_JSON_H

#include "base/base.h"
#include "str/str.h"

struct jv { const char *p; u32 n; };
/* the span of the value starting at p (whitespace skipped first); n 0 = not a value */
struct jv jv_at(const char *p, const char *end);
/* the value at a dotted path ("omcid.mib_state.gen", an array index as a number: "timeline.0.state"); false when absent */
bool jv_get(struct jv doc, const char *path, struct jv *out);
bool jv_is_null(struct jv v);
bool jv_is(struct jv v, char c);                 /* the value's first byte: '{' '[' '"' 't' 'f' 'n' or a digit / '-' */
/* a string value unescaped into out (\uXXXX below 0x100 = that byte; above, UTF-8); false when not a string or too long */
bool jv_str(struct jv v, char *out, u32 cap);
bool jv_s64(struct jv v, s64 *x);                /* an integer (a fraction is cut) */
bool jv_bool(struct jv v, bool *b);
/* iteration over an array's elements or an object's members (key: the key's string span, quotes included) */
struct jit { const char *p, *end; bool obj, first; };
bool jit_start(struct jv v, struct jit *it);
bool jit_next(struct jit *it, struct jv *key, struct jv *val);
u32 jv_count(struct jv arr);
/* convenience: a value at path of doc as s64 / string / bool, with a default */
s64 jv_get_s64(struct jv doc, const char *path, s64 def);
bool jv_get_str(struct jv doc, const char *path, char *out, u32 cap);
/* append a value's raw text (it is JSON already) */
void jv_put(strbuf *sb, struct jv v);
/* p[0..n) is exactly ONE JSON text by RFC 8259 (blanks around it allowed; strict where jv_at is lax: UTF-8, escapes, numbers,
 * literals), nested at most maxdepth deep, and (container) an object or an array: *out = the value without the blanks */
bool jv_strict(const char *p, u32 n, u32 maxdepth, bool container, struct jv *out);

#endif
