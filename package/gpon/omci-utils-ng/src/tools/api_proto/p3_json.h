/* SPDX-License-Identifier: GPL-2.0-only */
/* p3_json.h — the JSON option 3 needs and rt lacks: a string escaper for the writer side (strbuf does the rest) and a small
 * validating READER (find a member, read an integer / a string). PURE. No heap, no recursion past JSON_DEPTH. */
#ifndef P3_JSON_H
#define P3_JSON_H

#include "base/base.h"
#include "str/str.h"

#define JSON_DEPTH 32

/* "s" with '"' '\\' and every byte < 0x20 escaped (bytes >= 0x80 pass through: the caller's strings are UTF-8 or ASCII) */
void js_str(strbuf *sb, const char *s);
/* skip ONE JSON value at *p (whitespace first); false if malformed or nested deeper than JSON_DEPTH */
bool jv_skip(const char **p, const char *end, u32 depth);
/* the value of member `key` of the object obj[0..len) (top level only); false if obj is not a valid object or has no such member */
bool jv_member(const char *obj, u32 len, const char *key, const char **v, u32 *vlen);
/* a non-negative integer that fits in u32 */
bool jv_u32(const char *v, u32 vlen, u32 *out);
/* a string value, unescaped into out (cap incl. NUL); \uXXXX only below 0x80 */
bool jv_string(const char *v, u32 vlen, char *out, u32 cap);

#endif
