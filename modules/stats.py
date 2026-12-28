# -*- coding: utf-8 -*-
"""Single-pass numeric and categorical layer statistics via SearchCursor."""

import math
from collections import Counter


class StatsMixin:
    """Computes compact numeric and text cardinality summaries for local layers/tables."""

    def _is_skipped_numeric_field(self, base_low):
        if self._is_sensitive_field(base_low):
            return True
        if base_low in self._cfg("_SKIP_STAT_FIELD_NAMES"):
            return True
        prefixes = (
            self._skip_stat_prefixes
            if self._skip_stat_prefixes is not None
            else self._cfg("SKIP_STAT_FIELD_PREFIXES")
        )
        if any(base_low.startswith(str(pref).lower()) for pref in prefixes):
            return True
        suffixes = (
            self._skip_stat_suffixes
            if self._skip_stat_suffixes is not None
            else self._cfg("SKIP_STAT_FIELD_SUFFIXES")
        )
        return any(base_low.endswith(str(suf).lower()) for suf in suffixes)

    def _is_skipped_text_field(self, base_low):
        if self._is_sensitive_field(base_low):
            return True
        if base_low in self._cfg("_SKIP_TEXT_STAT_FIELD_NAMES"):
            return True
        suffixes = (
            self._skip_text_stat_suffixes
            if self._skip_text_stat_suffixes is not None
            else self._cfg("SKIP_TEXT_STAT_FIELD_SUFFIXES")
        )
        return any(base_low.endswith(str(suf).lower()) for suf in suffixes)

    def _stat_field_lists(self, obj, src, has_joins):
        """Return (numeric_fields, text_fields) excluding noise/ID/admin/free-text columns."""
        raw_fields = None
        if has_joins:
            try:
                raw_fields = self._arcpy().ListFields(obj)
            except Exception:
                raw_fields = None
        if raw_fields is None and src:
            try:
                dp = self._describe_cached(src)
                raw_fields = self._desc_get(dp, "fields") or []
            except Exception:
                raw_fields = []

        numeric_types = self._cfg("_NUMERIC_FIELD_TYPES")
        num_fields = []
        text_fields = []
        for f in raw_fields or []:
            ftype = self._try(f, "type")
            fname = str(self._try(f, "name", ""))
            base_low = fname.lower().rsplit(".", 1)[-1]
            if ftype in numeric_types and not self._is_skipped_numeric_field(base_low):
                num_fields.append(fname)
            elif ftype == "String" and not self._is_skipped_text_field(base_low):
                text_fields.append(fname)
        return num_fields, text_fields

    def _compute_combined_stats(self, cursor_target, num_fields, text_fields, where_clause=None):
        """Single-pass SearchCursor aggregation for numeric + categorical fields."""
        all_fields = list(num_fields) + list(text_fields)
        n_num = len(num_fields)
        n_txt = len(text_fields)

        num_nulls = [0] * n_num
        num_non_null = [0] * n_num
        sums = [0.0] * n_num
        all_int = [True] * n_num
        mins = [None] * n_num
        maxs = [None] * n_num

        txt_nulls = [0] * n_txt
        txt_blanks = [0] * n_txt
        txt_counters = [Counter() for _ in range(n_txt)]
        row_total = 0

        cursor_kwargs = {"where_clause": where_clause} if where_clause else {}
        with self._arcpy().da.SearchCursor(cursor_target, all_fields, **cursor_kwargs) as cur:
            for row in cur:
                row_total += 1
                for i in range(n_num):
                    val = row[i]
                    if val is None or (isinstance(val, float) and math.isnan(val)):
                        num_nulls[i] += 1
                        continue
                    num_non_null[i] += 1
                    if not isinstance(val, int) or isinstance(val, bool):
                        all_int[i] = False
                    sums[i] += val
                    if mins[i] is None or val < mins[i]:
                        mins[i] = val
                    if maxs[i] is None or val > maxs[i]:
                        maxs[i] = val

                for j in range(n_txt):
                    val = row[n_num + j]
                    if val is None:
                        txt_nulls[j] += 1
                        continue
                    sval = str(val).strip()
                    if not sval:
                        txt_blanks[j] += 1
                        continue
                    txt_counters[j][sval] += 1

        num_items = []
        num_any_nulls = False
        for i, fname in enumerate(num_fields):
            n_null = num_nulls[i]
            if n_null:
                num_any_nulls = True
            if num_non_null[i] == 0:
                num_items.append(f"{fname}[all-null, nulls={self._fmt_num(n_null)}]")
                continue
            lo, hi = mins[i], maxs[i]
            tot = int(round(sums[i])) if all_int[i] else sums[i]
            null_bit = f", nulls={self._fmt_num(n_null)}" if n_null else ""
            if lo == hi:
                num_items.append(f"{fname}[all={self._fmt_stat_val(lo)}{null_bit}]")
            else:
                num_items.append(
                    f"{fname}[sum={self._fmt_stat_val(tot)}, "
                    f"{self._fmt_stat_val(lo)}..{self._fmt_stat_val(hi)}{null_bit}]"
                )

        max_cat_label_len = self._cfg("MAX_CAT_LABEL_LEN")
        max_cat_values = self._cfg("MAX_CAT_VALUES_SHOWN")
        txt_items = []
        txt_any_missing = False
        for j, fname in enumerate(text_fields):
            n_null = txt_nulls[j]
            n_blank = txt_blanks[j]
            if n_null or n_blank:
                txt_any_missing = True
            miss_bits = []
            if n_null:
                miss_bits.append(f"nulls={self._fmt_num(n_null)}")
            if n_blank:
                miss_bits.append(f"blank={self._fmt_num(n_blank)}")
            miss_str = (", " + ", ".join(miss_bits)) if miss_bits else ""

            ctr = txt_counters[j]
            n_uniq = len(ctr)
            if n_uniq == 0:
                txt_items.append(f"{fname}[all-empty{miss_str}]")
            elif n_uniq == 1:
                only_val = next(iter(ctr))
                lbl = self._clean_snippet(only_val, max_cat_label_len)
                txt_items.append(f"{fname}[all='{lbl}'{miss_str}]")
            elif n_uniq <= max_cat_values:
                top_parts = [
                    f"{self._clean_snippet(k, max_cat_label_len)}={self._fmt_num(v)}"
                    for k, v in ctr.most_common(max_cat_values)
                ]
                txt_items.append(f"{fname}[{n_uniq} vals: {', '.join(top_parts)}{miss_str}]")
            else:
                txt_items.append(f"{fname}[{self._fmt_num(n_uniq)} unique{miss_str}]")

        return row_total, num_any_nulls, num_items, txt_any_missing, txt_items

    def _wrap_stat_block(self, label, meta_parts, items, extra_note=None):
        all_items = list(items)
        if extra_note:
            all_items.append(extra_note)
        if not all_items:
            return []
        prefix = f"        {label} ({', '.join(meta_parts)}): "
        lines = []
        chunk = max(1, self._cfg("STATS_PER_LINE"))
        for idx in range(0, len(all_items), chunk):
            part = "; ".join(all_items[idx : idx + chunk])
            lines.append((prefix + part) if idx == 0 else ("          " + part))
        return lines

    def _stats_lines(self, obj, src, full_bound, dq, sel_n, has_joins):
        """Build numeric + categorical stats lines without letting selections mask totals."""
        if not self._cfg("INCLUDE_LAYER_STATS"):
            return []

        num_fields, text_fields = self._stat_field_lists(obj, src, has_joins)
        if not num_fields and not text_fields:
            return []

        max_num = self._cfg("MAX_STATS_FIELDS")
        extra_num = 0
        if max_num and len(num_fields) > max_num:
            extra_num = len(num_fields) - max_num
            num_fields = num_fields[:max_num]

        max_txt = self._cfg("MAX_TEXT_STATS_FIELDS")
        extra_txt = 0
        if max_txt and len(text_fields) > max_txt:
            extra_txt = len(text_fields) - max_txt
            text_fields = text_fields[:max_txt]

        max_rows = self._cfg("MAX_STATS_ROWS")
        lines = []

        if full_bound is None:
            lines.append("        stats: (skipped, row count unavailable)")
        elif full_bound > max_rows:
            lines.append(
                f"        stats: (skipped, {self._fmt_num(full_bound)} rows > {self._fmt_num(max_rows)})"
            )
        elif full_bound == 0:
            lines.append("        stats: (0 rows)")
        else:
            use_src = bool(src) and not has_joins
            can_cache = use_src and not dq
            cache_key = (self._norm_key(src), tuple(num_fields), tuple(text_fields)) if can_cache else None

            try:
                if cache_key and cache_key in self._stats_cache:
                    res = self._stats_cache[cache_key]
                elif use_src:
                    res = self._compute_combined_stats(
                        src, num_fields, text_fields, where_clause=dq or None
                    )
                    if can_cache:
                        self._stats_cache[cache_key] = res
                else:
                    res = self._compute_combined_stats(obj, num_fields, text_fields)

                row_total, num_nulls, num_items, txt_miss, txt_items = res
                if row_total == 0:
                    lines.append("        stats: (0 rows)")
                else:
                    base_meta = [f"n={self._fmt_num(row_total)}"]
                    if not use_src and sel_n:
                        base_meta.append("selected")
                    elif dq:
                        base_meta.append("filtered")

                    if num_items:
                        n_meta = list(base_meta) + ([] if num_nulls else ["0 nulls"])
                        extra = f"... (+{extra_num} more numeric)" if extra_num else None
                        lines.extend(self._wrap_stat_block("stats", n_meta, num_items, extra))
                    if txt_items:
                        t_meta = list(base_meta) + ([] if txt_miss else ["0 nulls"])
                        extra = f"... (+{extra_txt} more text)" if extra_txt else None
                        lines.extend(self._wrap_stat_block("cats", t_meta, txt_items, extra))
            except Exception as exc:
                self.note(f"stats {self._try(obj, 'name', '?')}", exc)

        min_sel = self._cfg("MIN_SELECTION_STATS_ROWS")
        if (
            min_sel is not None
            and full_bound is not None
            and sel_n >= min_sel
            and sel_n <= max_rows
            and sel_n < full_bound
            and not has_joins
        ):
            try:
                s_total, s_num_nulls, s_num_items, _, _ = self._compute_combined_stats(
                    obj, num_fields, []
                )
                if s_total > 0 and s_num_items:
                    s_meta = [f"n={self._fmt_num(s_total)}", "selected"]
                    if not s_num_nulls:
                        s_meta.append("0 nulls")
                    lines.extend(self._wrap_stat_block("sel stats", s_meta, s_num_items))
            except Exception as exc:
                self.note(f"sel stats {self._try(obj, 'name', '?')}", exc)

        return lines
