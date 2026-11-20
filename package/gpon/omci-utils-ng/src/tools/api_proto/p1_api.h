/* SPDX-License-Identifier: GPL-2.0-only */
/* p1_api.h — the entry points the size probe keeps (-Wl,-u,…) when it links option 1 into a copy of omcid */
#ifndef P1_API_H
#define P1_API_H
int p1_api_start(const char *sock);
#endif
