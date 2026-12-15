import json
import math
import os
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
import odds_engine

DEFAULT_LEAGUE_ID = 1526656
ESPN_TEAM_ID_TO_MGR = {
    1: "Jack",
    2: "Eli",
    3: "Brett",
    4: "David",
    5: "Cav",
    6: "Max",
    7: "Austin",
    8: "Matt",
    9: "Sean",
    10: "Keith",
    11: "Noah",
    12: "Lukas",
}

# Empirical single-player weekly std dev model by ESPN defaultPositionId
# (1=QB, 2=RB, 3=WR, 4=TE, 5=K, 16=D/ST)
POS_STD_PARAMS = {
    1: (0.36, 4.5),   # QB
    2: (0.52, 4.0),   # RB
    3: (0.56, 4.0),   # WR
    4: (0.58, 3.5),   # TE
    5: (0.45, 3.2),   # K
    16: (0.00, 5.8),  # D/ST (relatively flat high variance)
}


def _norm_cdf(z):
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def _get_espn_credentials():
    """Load private ESPN credentials safely from st.secrets, env vars, or local fallback."""
    league_id = DEFAULT_LEAGUE_ID
    espn_s2 = ""
    swid = ""

    # 1. Streamlit Secrets (Cloud or local .streamlit/secrets.toml)
    try:
        sec = st.secrets
        if "espn" in sec:
            sub = sec["espn"]
            league_id = int(sub.get("league_id", sub.get("LEAGUE_ID", league_id)))
            espn_s2 = str(sub.get("espn_s2", sub.get("ESPN_S2", "")) or "").strip()
            swid = str(sub.get("swid", sub.get("SWID", "")) or "").strip()
        if not espn_s2:
            league_id = int(sec.get("ESPN_LEAGUE_ID", sec.get("DFFL_LEAGUE_ID", league_id)))
            espn_s2 = str(sec.get("ESPN_S2", sec.get("espn_s2", "")) or "").strip()
            swid = str(sec.get("ESPN_SWID", sec.get("SWID", sec.get("swid", ""))) or "").strip()
    except Exception:
        pass

    # 2. Environment variables
    if not espn_s2:
        league_id = int(os.environ.get("ESPN_LEAGUE_ID", os.environ.get("DFFL_LEAGUE_ID", league_id)))
        espn_s2 = os.environ.get("ESPN_S2", "").strip()
        swid = os.environ.get("ESPN_SWID", os.environ.get("SWID", "")).strip()

    # 3. Local-only fallback to update_weekly.py (never present/used if secrets exist on Cloud)
    if not espn_s2 or not swid:
        try:
            import update_weekly
            league_id = int(getattr(update_weekly, "LEAGUE_ID", league_id))
            espn_s2 = str(getattr(update_weekly, "ESPN_S2", "") or "").strip()
            swid = str(getattr(update_weekly, "SWID", "") or "").strip()
        except Exception:
            pass

    if swid and not swid.startswith("{"):
        swid = "{" + swid.strip("{}") + "}"

    return league_id, espn_s2, swid


def _remaining_game_fraction(st_info):
    """Estimate fraction of NFL game remaining (0.0 to 1.0) from ESPN scoreboard status."""
    if not st_info:
        return 0.0
    state = st_info.get("state", "")
    if state == "pre":
        return 1.0
    if state == "post":
        return 0.0
    if state == "in":
        period = int(st_info.get("period", 1) or 1)
        clock = float(st_info.get("clock", 0.0) or 0.0)
        if period <= 4:
            secs_left = (4 - period) * 900.0 + min(max(clock, 0.0), 900.0)
            return min(max(secs_left / 3600.0, 0.03), 1.0)
        # Overtime
        return 0.05
    return 0.0


def _player_weekly_proj(player_obj, scoring_period):
    for st_row in player_obj.get("stats", []):
        if (
            st_row.get("scoringPeriodId") == scoring_period
            and st_row.get("statSourceId") == 1
            and st_row.get("statSplitTypeId") == 1
        ):
            return float(st_row.get("appliedTotal", 0.0) or 0.0)
    return 0.0


@st.cache_data(ttl=60, show_spinner=False)
def fetch_espn_live_week(season_int):
    """
    Single lightweight ESPN API call (+ public NFL scoreboard) cached 60s across all users.
    Returns live actuals, ESPN live projections, remaining starter counts, remaining std devs,
    and independently calculated matchup Win % for the active matchup period.
    """
    league_id, espn_s2, swid = _get_espn_credentials()
    if not espn_s2 or not swid:
        return {
            "ok": False,
            "error": (
                "Private ESPN credentials not configured. Add `ESPN_LEAGUE_ID`, `ESPN_S2`, and `ESPN_SWID` "
                "in Streamlit Cloud → App Settings → Secrets (or local `.streamlit/secrets.toml`)."
            ),
        }

    url = (
        f"https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/{int(season_int)}"
        f"/segments/0/leagues/{league_id}?view=mMatchupScore&view=mBoxscore&view=mTeam"
    )
    req = urllib.request.Request(
        url,
        headers={
            "Cookie": f"espn_s2={espn_s2}; SWID={swid}",
            "User-Agent": "Mozilla/5.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return {"ok": False, "error": f"ESPN API request failed: {exc}"}

    cur_wk = int(data.get("scoringPeriodId") or 0)
    cur_mp = int(data.get("status", {}).get("currentMatchupPeriod") or cur_wk)
    if cur_wk <= 0:
        return {"ok": False, "error": "ESPN returned an invalid scoring period."}

    # Public NFL scoreboard for exact game states (pre / in / post) & quarter/clock
    pro_status = {}
    sb_url = (
        f"https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
        f"?dates={int(season_int)}&seasontype=2&week={cur_wk}"
    )
    try:
        sb_req = urllib.request.Request(sb_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(sb_req, timeout=10) as sb_resp:
            sb = json.loads(sb_resp.read().decode("utf-8"))
        for ev in sb.get("events", []):
            comp = (ev.get("competitions") or [{}])[0]
            st_obj = comp.get("status", {})
            st_type = st_obj.get("type", {})
            st_val = st_type.get("state", "")
            period = st_obj.get("period", 0)
            clock = st_obj.get("clock", 0.0)
            for c in comp.get("competitors", []):
                pt_id = int(c.get("team", {}).get("id", 0) or 0)
                if pt_id:
                    pro_status[pt_id] = {
                        "state": st_val,
                        "period": period,
                        "clock": clock,
                    }
    except Exception:
        pass

    team_live = {}
    matchups_live = []

    for m in data.get("schedule", []):
        if int(m.get("matchupPeriodId") or 0) != cur_mp:
            continue

        pair_sides = {}
        for side_lbl in ("home", "away"):
            side = m.get(side_lbl) or {}
            tid = int(side.get("teamId") or 0)
            mgr = ESPN_TEAM_ID_TO_MGR.get(tid)
            if not mgr:
                continue

            live_pts = float(side.get("totalPointsLive") if side.get("totalPointsLive") is not None else side.get("totalPoints", 0.0) or 0.0)
            proj_pts = float(side.get("totalProjectedPointsLive") if side.get("totalProjectedPointsLive") is not None else live_pts)

            entries = (side.get("rosterForCurrentScoringPeriod") or {}).get("entries", [])
            starters = [e for e in entries if int(e.get("lineupSlotId", 20)) not in (20, 21)]

            ytp_cnt = 0
            ip_cnt = 0
            final_cnt = 0
            rem_var = 0.0
            has_dst_rem = False

            for e in starters:
                pl = (e.get("playerPoolEntry") or {}).get("player") or {}
                pt_id = int(pl.get("proTeamId") or 0)
                pos_id = int(pl.get("defaultPositionId") or 3)
                st_info = pro_status.get(pt_id)

                if not st_info:
                    # Bye or FA
                    final_cnt += 1
                    continue

                state = st_info["state"]
                if state == "post":
                    final_cnt += 1
                    continue

                frac = _remaining_game_fraction(st_info)
                if state == "pre":
                    ytp_cnt += 1
                else:
                    ip_cnt += 1

                if pos_id == 16:
                    has_dst_rem = True

                p_proj = _player_weekly_proj(pl, cur_wk)
                slope, floor_sd = POS_STD_PARAMS.get(pos_id, (0.52, 4.0))
                p_sd = max(floor_sd, slope * max(p_proj, 0.0))
                rem_var += frac * (p_sd ** 2)

            rem_cnt = ytp_cnt + ip_cnt
            rem_mean = max(0.0, proj_pts - live_pts) if rem_cnt > 0 else 0.0
            if rem_cnt == 0:
                proj_pts = live_pts
                rem_std = 0.0
            else:
                rem_std = math.sqrt(rem_var) if rem_var > 0 else max(3.5, 0.45 * rem_mean)

            # Realistic minimum remaining score floor (offense practically >= -2, D/ST >= -8)
            min_rem = -8.0 if has_dst_rem else (-2.0 if rem_cnt == 1 else 0.0)

            info = {
                "team": mgr,
                "live": round(live_pts, 2),
                "proj": round(proj_pts, 2),
                "rem_mean": round(rem_mean, 2),
                "rem_std": round(rem_std, 2),
                "min_rem": min_rem,
                "ytp": ytp_cnt,
                "ip": ip_cnt,
                "final": final_cnt,
                "rem_cnt": rem_cnt,
            }
            team_live[mgr] = info
            pair_sides[side_lbl] = info

        if "home" in pair_sides and "away" in pair_sides:
            h, a = pair_sides["home"], pair_sides["away"]
            is_final = (h["rem_cnt"] == 0 and a["rem_cnt"] == 0)

            # Analytical Win % (with floor feasibility check when one side is done)
            if is_final:
                if h["live"] > a["live"]:
                    h_wp = 1.0
                elif a["live"] > h["live"]:
                    h_wp = 0.0
                else:
                    h_wp = 0.5
            else:
                # Check strict floor guarantee (e.g., leader is done or ahead by more than possible negative swing)
                h_floor = h["live"] + (h["min_rem"] if h["rem_cnt"] > 0 else 0.0)
                a_floor = a["live"] + (a["min_rem"] if a["rem_cnt"] > 0 else 0.0)
                if a["rem_cnt"] == 0 and h_floor > a["live"]:
                    h_wp = 1.0
                elif h["rem_cnt"] == 0 and a_floor > h["live"]:
                    h_wp = 0.0
                else:
                    diff_mean = h["proj"] - a["proj"]
                    diff_std = math.sqrt(h["rem_std"] ** 2 + a["rem_std"] ** 2)
                    if diff_std <= 1e-6:
                        h_wp = 1.0 if diff_mean > 0 else (0.0 if diff_mean < 0 else 0.5)
                    else:
                        h_wp = _norm_cdf(diff_mean / diff_std)

            matchups_live.append({
                "home": h["team"],
                "away": a["team"],
                "home_wp": round(h_wp, 4),
                "away_wp": round(1.0 - h_wp, 4),
                "is_final": is_final,
            })

    try:
        now_et = datetime.now(ZoneInfo("America/New_York")).strftime("%I:%M %p %Z").lstrip("0")
    except Exception:
        now_et = datetime.now().strftime("%H:%M")

    return {
        "ok": True,
        "week": cur_wk,
        "matchup_period": cur_mp,
        "updated_at": now_et,
        "teams": team_live,
        "matchups": matchups_live,
    }


def build_machine_payload(games, live_data=None):
    """Build a tiny (~3–4 KB) JSON payload for the client-side Playoff Machine."""
    if games is None or games.empty:
        return None

    df = games.copy()
    df["Season_Str"] = df["Season"].astype(str).str.replace(r"\.0$", "", regex=True).str.strip()
    df["Week_Num"] = pd.to_numeric(df["Week"], errors="coerce").fillna(0).astype(int)
    df["Pts_Num"] = pd.to_numeric(df["Actual_Points"], errors="coerce").fillna(0.0)
    df["Team_Clean"] = df["Team_Name"].astype(str).str.strip()

    reg = df[(df["Game_Type"] == 1) & (df["Pts_Num"] > 0) & (df["Team_Clean"].str.upper() != "CAM")].copy()
    if reg.empty:
        return None

    szn_nums = sorted(
        [int(s) for s in reg["Season_Str"].unique() if s.isdigit()],
        reverse=True,
    )
    if not szn_nums:
        return None

    szn_int = szn_nums[0]
    szn_str = str(szn_int)
    szn_reg = reg[reg["Season_Str"] == szn_str].copy()

    through_wk = int(szn_reg["Week_Num"].max())
    reg_total_wks = max(through_wk, 14 if szn_int >= 2021 else 13)

    teams_list = sorted(szn_reg["Team_Clean"].unique().tolist())
    rem_pairs = odds_engine._infer_remaining_schedule(
        szn_reg, through_wk, reg_total_wks, teams_list, szn_clean=szn_str
    )

    teams_data = []
    all_pts = szn_reg["Pts_Num"].values
    szn_min = float(np.min(all_pts)) if len(all_pts) else 60.0
    szn_max = float(np.max(all_pts)) if len(all_pts) else 170.0
    lg_mean = float(np.mean(all_pts)) if len(all_pts) else 105.0
    lg_std = float(np.std(all_pts, ddof=1)) if len(all_pts) > 1 else 20.0

    for tm in teams_list:
        sub = szn_reg[szn_reg["Team_Clean"] == tm]
        w = int(sub["W"].sum())
        l = int(sub["L"].sum())
        t = int(sub["T"].sum())
        pf = round(float(sub["Pts_Num"].sum()), 2)
        pts = sub["Pts_Num"].values
        n_g = len(pts)
        raw_mean = float(np.mean(pts)) if n_g else lg_mean
        raw_std = float(np.std(pts, ddof=1)) if n_g > 1 else lg_std
        shrunk_std = float(np.clip(0.75 * raw_std + 0.25 * lg_std, 10.0, 42.0))
        teams_data.append({
            "name": tm,
            "w": w,
            "l": l,
            "t": t,
            "pf": pf,
            "ppg": round(raw_mean, 2),
            "std": round(shrunk_std, 2),
        })

    teams_data.sort(key=lambda x: (x["w"] + 0.5 * x["t"], x["pf"]), reverse=True)
    name_to_idx = {x["name"]: i for i, x in enumerate(teams_data)}

    # Attach live ESPN info to matching week games if valid (live_wk > through_wk)
    live_wk = None
    live_meta = None
    live_teams = {}
    live_wp_lookup = {}
    if live_data and live_data.get("ok"):
        lwk = int(live_data.get("week") or 0)
        rem_wk_set = {int(wk) for wk, _, _ in rem_pairs}
        if lwk > through_wk and lwk in rem_wk_set:
            live_wk = lwk
            live_teams = live_data.get("teams") or {}
            for lm in live_data.get("matchups") or []:
                live_wp_lookup[(lm["home"], lm["away"])] = (lm["home_wp"], lm["away_wp"], lm["is_final"])
                live_wp_lookup[(lm["away"], lm["home"])] = (lm["away_wp"], lm["home_wp"], lm["is_final"])
            n_final = sum(1 for lm in (live_data.get("matchups") or []) if lm.get("is_final"))
            n_tot = len(live_data.get("matchups") or [])
            live_meta = {
                "week": live_wk,
                "updated_at": live_data.get("updated_at", ""),
                "n_final": n_final,
                "n_active": max(0, n_tot - n_final),
            }

    games_data = []
    for gi, (wk, t1, t2) in enumerate(sorted(rem_pairs, key=lambda x: (x[0], x[1]))):
        if t1 in name_to_idx and t2 in name_to_idx:
            g_obj = {
                "id": gi,
                "wk": int(wk),
                "t1": name_to_idx[t1],
                "t2": name_to_idx[t2],
            }
            if live_wk is not None and int(wk) == live_wk and t1 in live_teams and t2 in live_teams:
                l1 = live_teams[t1]
                l2 = live_teams[t2]
                wp1, wp2, is_fin = live_wp_lookup.get((t1, t2), (0.5, 0.5, l1["rem_cnt"] == 0 and l2["rem_cnt"] == 0))
                g_obj["live"] = {
                    "s1_live": l1["live"],
                    "s2_live": l2["live"],
                    "s1_proj": l1["proj"],
                    "s2_proj": l2["proj"],
                    "s1_rem_mean": l1["rem_mean"],
                    "s2_rem_mean": l2["rem_mean"],
                    "s1_rem_std": l1["rem_std"],
                    "s2_rem_std": l2["rem_std"],
                    "s1_min_rem": l1["min_rem"],
                    "s2_min_rem": l2["min_rem"],
                    "s1_rem_cnt": l1["rem_cnt"],
                    "s2_rem_cnt": l2["rem_cnt"],
                    "wp1": wp1,
                    "wp2": wp2,
                    "is_final": bool(is_fin),
                }
            games_data.append(g_obj)

    return {
        "season": szn_str,
        "through_wk": through_wk,
        "reg_total_wks": reg_total_wks,
        "szn_min": round(szn_min, 1),
        "szn_max": round(szn_max, 1),
        "teams": teams_data,
        "games": games_data,
        "live_meta": live_meta,
    }


def render_playoff_machine(games):
    base_payload = build_machine_payload(games, live_data=None)
    if not base_payload:
        st.info("No regular-season data available for the Playoff Machine.")
        return

    if not base_payload["games"]:
        szn_s = str(base_payload["season"])
        st.markdown(f"### {szn_s} DFFL Regular Season Finalized")
        st.info(
            f"The {szn_s} regular season is complete (through Week {base_payload['through_wk']}). "
            "The Playoff Machine is frozen for the postseason — switch to **Playoff Brackets** above to follow the live bracket."
        )
        reg_f = games[
            (games["Season"].astype(str).str.replace(r"\.0$", "", regex=True).str.strip() == szn_s)
            & (games["Game_Type"] == 1)
        ].copy()
        if not reg_f.empty:
            st_f = reg_f.groupby("Team_Name").agg(
                W=("W", "sum"), L=("L", "sum"), T=("T", "sum"), PF=("Actual_Points", "sum")
            ).reset_index()
            st_f["GP"] = st_f["W"] + st_f["L"] + st_f["T"]
            st_f["WP"] = (st_f["W"] + 0.5 * st_f["T"]) / st_f["GP"].replace(0, 1)
            st_f = st_f.sort_values(["WP", "PF"], ascending=[False, False]).reset_index(drop=True)

            def _fmt_tm(idx):
                if idx >= len(st_f):
                    return "TBD"
                r = st_f.iloc[idx]
                rec = f"{int(r['W'])}-{int(r['L'])}" + (f"-{int(r['T'])}" if int(r['T']) > 0 else "")
                return f"<b>#{idx+1} {r['Team_Name']}</b> <span style='color:#64748b;font-weight:500;'>({rec}, {float(r['PF']):.1f} PF)</span>"

            cards_html = f"""
            <style>
              .pm-final-grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(230px, 1fr)); gap:10px; margin:10px 0 6px 0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; }}
              .pm-final-card {{ background:#ffffff; border:1px solid #e2e8f0; border-radius:8px; padding:10px 12px; font-size:13px; line-height:1.55; color:#0f172a; }}
              .pm-final-card.bye {{ border-left:4px solid #16a34a; }}
              .pm-final-card.qf  {{ border-left:4px solid #2563eb; }}
              .pm-final-card.lpg {{ border-left:4px solid #dc2626; }}
              .pm-final-ttl {{ font-size:11px; font-weight:800; text-transform:uppercase; letter-spacing:0.04em; color:#475569; margin-bottom:5px; }}
            </style>
            <div class="pm-final-grid">
              <div class="pm-final-card bye">
                <div class="pm-final-ttl">Week 15 First-Round Byes</div>
                <div>{_fmt_tm(0)}</div>
                <div>{_fmt_tm(1)}</div>
              </div>
              <div class="pm-final-card qf">
                <div class="pm-final-ttl">Quarterfinal 1 (#3 vs #6)</div>
                <div>{_fmt_tm(2)}</div>
                <div>{_fmt_tm(5)}</div>
              </div>
              <div class="pm-final-card qf">
                <div class="pm-final-ttl">Quarterfinal 2 (#4 vs #5)</div>
                <div>{_fmt_tm(3)}</div>
                <div>{_fmt_tm(4)}</div>
              </div>
              <div class="pm-final-card lpg">
                <div class="pm-final-ttl">Last Place Game (#11 vs #12)</div>
                <div>{_fmt_tm(len(st_f)-2)}</div>
                <div>{_fmt_tm(len(st_f)-1)}</div>
              </div>
            </div>
            """
            st.markdown(cards_html, unsafe_allow_html=True)
        return

    rem_wks = sorted({g["wk"] for g in base_payload["games"]})
    wk_range = f"Weeks {rem_wks[0]}–{rem_wks[-1]}" if len(rem_wks) > 1 else f"Week {rem_wks[0]}"
    szn_int = int(base_payload["season"]) if base_payload["season"].isdigit() else 2026

    # Session state for opt-in Live ESPN mode (zero calls on page load)
    if "pm_live_enabled" not in st.session_state:
        st.session_state["pm_live_enabled"] = False

    hdr_c1, hdr_c2, hdr_c3 = st.columns([3.2, 1.3, 0.9])
    with hdr_c1:
        st.markdown(f"### {base_payload['season']} DFFL Playoff Machine ({wk_range})")
    with hdr_c2:
        btn_lbl = (
            f"Refresh Live ESPN (W{rem_wks[0]})"
            if st.session_state["pm_live_enabled"]
            else f"Pull Live ESPN (W{rem_wks[0]})"
        )
        if st.button(btn_lbl, key="pm_pull_espn_btn", use_container_width=True):
            st.session_state["pm_live_enabled"] = True
            fetch_espn_live_week.clear()
    with hdr_c3:
        if st.session_state["pm_live_enabled"]:
            if st.button("Clear Live", key="pm_clear_espn_btn", use_container_width=True):
                st.session_state["pm_live_enabled"] = False
                st.rerun()

    live_data = None
    live_banner = None
    if st.session_state["pm_live_enabled"]:
        with st.spinner("Fetching live Week scores & projections from ESPN..."):
            live_data = fetch_espn_live_week(szn_int)
        if not live_data or not live_data.get("ok"):
            st.warning((live_data or {}).get("error", "Could not load live ESPN data."))
            st.session_state["pm_live_enabled"] = False
            live_data = None
        else:
            lwk = int(live_data.get("week") or 0)
            if lwk <= base_payload["through_wk"]:
                st.info(
                    f"ESPN's active matchup period is still **Week {lwk}**, which is already finalized in DFFL standings. "
                    "Live mode will activate automatically once the next week opens on ESPN."
                )
                live_data = None
            else:
                n_fin = sum(1 for m in live_data.get("matchups", []) if m.get("is_final"))
                n_act = len(live_data.get("matchups", [])) - n_fin
                live_banner = (
                    f"**Live ESPN Week {lwk}** loaded ({live_data.get('updated_at', '')}, 60s shared cache) — "
                    f"**{n_fin} Final** (auto-locked), **{n_act} Active**. "
                    "Deltas compare your manual picks against the **current live state**."
                )

    payload = build_machine_payload(games, live_data=live_data) if live_data else base_payload

    if live_banner:
        st.success(live_banner)
    else:
        st.caption(
            "Pick winners or type exact scores for any remaining games to see **Playoff**, **Bye**, and **Last Place Game** "
            "odds update instantly in your browser (zero server reruns). Click **Pull Live ESPN** during the week to layer in real-time scores, projections, and Win %."
        )

    payload_json = json.dumps(payload)
    n_wks = len(rem_wks)
    has_live = bool(payload.get("live_meta"))
    iframe_height = (1310 if has_live else 1175) if n_wks >= 2 else (1245 if has_live else 1115)

    html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 2px 2px 12px 2px;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    color: #0f172a;
    background: transparent;
    font-size: 13px;
  }}

  /* Toolbar */
  .pm-toolbar {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    padding: 8px 12px;
    margin-bottom: 10px;
  }}
  .pm-btn-group {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
  }}
  .pm-btn {{
    appearance: none;
    border: 1px solid #cbd5e1;
    background: #ffffff;
    color: #0f172a;
    font-size: 12px;
    font-weight: 600;
    padding: 5px 10px;
    border-radius: 6px;
    cursor: pointer;
    transition: all 0.12s ease;
  }}
  .pm-btn:hover {{ background: #f1f5f9; border-color: #94a3b8; }}
  .pm-btn.danger {{
    color: #b91c1c;
    border-color: #fecaca;
    background: #fef2f2;
  }}
  .pm-btn.danger:hover {{ background: #fee2e2; }}
  .pm-btn.live-accent {{
    color: #0369a1;
    border-color: #7dd3fc;
    background: #f0f9ff;
  }}
  .pm-btn.live-accent:hover {{ background: #e0f2fe; }}

  .pm-seg {{
    display: inline-flex;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    overflow: hidden;
    background: #ffffff;
  }}
  .pm-seg button {{
    border: none;
    background: transparent;
    padding: 5px 9px;
    font-size: 11.5px;
    font-weight: 600;
    color: #475569;
    cursor: pointer;
  }}
  .pm-seg button.active {{
    background: #0f172a;
    color: #ffffff;
  }}
  .pm-seg button.live-tab.active {{
    background: #0284c7;
    color: #ffffff;
  }}
  .pm-status {{
    font-size: 11.5px;
    color: #475569;
    font-weight: 600;
  }}
  .pm-status strong {{ color: #0f172a; }}

  /* Standings Table */
  .pm-table-wrap {{
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    overflow-x: auto;
    background: #ffffff;
    margin-bottom: 10px;
  }}
  table.pm-table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 12.5px;
    white-space: nowrap;
  }}
  table.pm-table thead th {{
    background: #f8fafc;
    color: #334155;
    font-weight: 700;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    padding: 7px 8px;
    border-bottom: 1px solid #cbd5e1;
    text-align: center;
  }}
  table.pm-table thead th.left {{ text-align: left; }}
  table.pm-table tbody td {{
    padding: 5.5px 8px;
    border-bottom: 1px solid #f1f5f9;
    text-align: center;
    vertical-align: middle;
  }}
  table.pm-table tbody tr:last-child td {{ border-bottom: none; }}
  table.pm-table tbody tr:hover {{ background: #f8fafc; }}

  tr.cut-bye td {{ border-bottom: 2px solid #93c5fd !important; }}
  tr.cut-po td {{ border-bottom: 2px solid #64748b !important; }}
  tr.cut-lp td {{ border-top: 2px solid #fca5a5 !important; }}

  .seed-badge {{
    display: inline-block;
    min-width: 22px;
    padding: 1px 5px;
    border-radius: 4px;
    font-weight: 700;
    font-size: 11.5px;
  }}
  .seed-bye {{ background: #dcfce7; color: #166534; }}
  .seed-po {{ background: #dbeafe; color: #1e40af; }}
  .seed-out {{ background: #f1f5f9; color: #475569; }}
  .seed-lp {{ background: #fee2e2; color: #991b1b; }}

  .tm-cell {{
    text-align: left !important;
    font-weight: 700;
    color: #0f172a;
  }}
  .rec-sub {{
    font-size: 10.5px;
    color: #64748b;
    font-weight: 500;
    margin-left: 3px;
  }}
  .pf-sub {{
    font-size: 10.5px;
    color: #0284c7;
    font-weight: 600;
    display: block;
    line-height: 1.1;
  }}

  .odds-main {{ font-weight: 700; color: #0f172a; }}
  .odds-ml {{ font-size: 11px; color: #475569; font-weight: 600; margin-left: 4px; }}
  .odds-clinched {{ color: #15803d; font-weight: 800; font-size: 11.5px; }}
  .odds-elim {{ color: #94a3b8; font-weight: 700; font-size: 11.5px; }}
  .odds-lp-lock {{ color: #b91c1c; font-weight: 800; font-size: 11.5px; }}

  .delta {{
    display: inline-block;
    font-size: 10.5px;
    font-weight: 700;
    padding: 1px 4px;
    border-radius: 4px;
    margin-left: 4px;
  }}
  .delta-up {{ background: #dcfce7; color: #15803d; }}
  .delta-dn {{ background: #fee2e2; color: #b91c1c; }}
  .delta-bad-up {{ background: #fee2e2; color: #b91c1c; }}
  .delta-bad-dn {{ background: #dcfce7; color: #15803d; }}

  /* Projected Week 15 Bracket */
  .pm-bracket-bar {{
    display: grid;
    grid-template-columns: repeat(4, minmax(180px, 1fr));
    gap: 8px;
    margin-bottom: 12px;
  }}
  .bk-card {{
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    padding: 8px 10px;
  }}
  .bk-card.bk-bye {{ border-left: 3px solid #16a34a; }}
  .bk-card.bk-qf {{ border-left: 3px solid #2563eb; }}
  .bk-card.bk-lp {{ border-left: 3px solid #dc2626; }}
  .bk-title {{
    font-size: 10.5px;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: #64748b;
    margin-bottom: 5px;
  }}
  .bk-row {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 12px;
    font-weight: 600;
    padding: 2px 0;
  }}
  .bk-seed {{ color: #64748b; font-size: 11px; margin-right: 4px; }}
  .bk-rec {{ font-size: 11px; color: #475569; font-weight: 500; }}
  .bk-tie-warn {{
    margin-top: 4px;
    font-size: 10.5px;
    color: #b45309;
    background: #fffbeb;
    border: 1px solid #fde68a;
    border-radius: 4px;
    padding: 2px 6px;
    font-weight: 600;
  }}

  /* Matchup Grid */
  .pm-weeks-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(295px, 1fr));
    gap: 10px;
  }}
  .wk-col {{
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    padding: 8px;
  }}
  .wk-col.wk-live {{
    background: #f0f9ff;
    border-color: #bae6fd;
  }}
  .wk-hdr {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 0 2px 6px 2px;
    margin-bottom: 6px;
    border-bottom: 1px solid #e2e8f0;
  }}
  .wk-title {{
    font-weight: 800;
    font-size: 12.5px;
    color: #0f172a;
    display: flex;
    align-items: center;
    gap: 5px;
  }}
  .live-pill {{
    font-size: 9.5px;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    background: #0284c7;
    color: #ffffff;
    padding: 1.5px 5px;
    border-radius: 4px;
  }}
  .wk-hdr-actions {{
    display: flex;
    align-items: center;
    gap: 4px;
  }}
  .wk-clear {{
    border: none;
    background: transparent;
    color: #64748b;
    font-size: 11px;
    font-weight: 600;
    cursor: pointer;
    padding: 2px 5px;
    border-radius: 4px;
  }}
  .wk-clear:hover {{ background: #e2e8f0; color: #0f172a; }}
  .wk-clear.apply-proj {{
    color: #0369a1;
    background: #e0f2fe;
  }}
  .wk-clear.apply-proj:hover {{ background: #bae6fd; }}

  .gm-card {{
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 7px;
    padding: 6px 7px;
    margin-bottom: 6px;
    transition: border-color 0.12s ease;
  }}
  .gm-card:last-child {{ margin-bottom: 0; }}
  .gm-card.picked {{ border-color: #93c5fd; background: #fafdff; }}
  .gm-card.is-final {{ border-color: #86efac; background: #f8fffb; }}

  .gm-row {{
    display: grid;
    grid-template-columns: 1fr 48px 34px 48px 1fr;
    gap: 4px;
    align-items: center;
  }}
  .tm-btn {{
    appearance: none;
    border: 1px solid #cbd5e1;
    background: #ffffff;
    border-radius: 5px;
    padding: 5px 5px;
    cursor: pointer;
    text-align: center;
    line-height: 1.15;
    transition: all 0.1s ease;
    color: #0f172a;
  }}
  .tm-btn:hover {{ border-color: #64748b; background: #f8fafc; }}
  .tm-btn .t-nm {{ display: block; font-weight: 700; font-size: 12px; }}
  .tm-btn .t-rc {{ display: block; font-size: 10px; color: #64748b; font-weight: 600; }}
  .tm-btn.win {{ background: #0f172a; border-color: #0f172a; color: #ffffff; }}
  .tm-btn.win .t-rc {{ color: #cbd5e1; }}
  .tm-btn.lose {{ background: #f8fafc; border-color: #e2e8f0; color: #94a3b8; }}
  .tm-btn.lose .t-rc {{ color: #cbd5e1; }}
  .tm-btn.tie {{ background: #fef3c7; border-color: #f59e0b; color: #92400e; }}

  .sim-btn {{
    appearance: none;
    border: 1px solid #e2e8f0;
    background: #f1f5f9;
    color: #475569;
    font-size: 10px;
    font-weight: 700;
    padding: 6px 2px;
    border-radius: 5px;
    cursor: pointer;
    text-transform: uppercase;
  }}
  .sim-btn.active {{ background: #e0f2fe; border-color: #7dd3fc; color: #0369a1; }}
  .sim-btn:hover {{ background: #e2e8f0; }}

  .sc-in {{
    width: 100%;
    border: 1px solid #cbd5e1;
    border-radius: 5px;
    padding: 5px 3px;
    font-size: 11.5px;
    font-weight: 600;
    text-align: center;
    color: #0f172a;
    background: #ffffff;
    -moz-appearance: textfield;
  }}
  .sc-in::-webkit-outer-spin-button,
  .sc-in::-webkit-inner-spin-button {{ -webkit-appearance: none; margin: 0; }}
  .sc-in::placeholder {{ color: #cbd5e1; font-weight: 500; }}
  .sc-in:focus {{ outline: none; border-color: #2563eb; box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.14); }}
  .sc-in.has-val {{ background: #eff6ff; border-color: #60a5fa; color: #1e3a8a; }}
  .sc-in.final-val {{ background: #f0fdf4; border-color: #4ade80; color: #166534; }}

  /* Live ESPN Strip inside active-week cards */
  .lv-strip {{
    margin-top: 5px;
    padding-top: 4px;
    border-top: 1px dashed #e2e8f0;
    font-size: 10.5px;
    color: #334155;
  }}
  .lv-strip.overridden {{ opacity: 0.55; }}
  .lv-meta {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 6px;
    margin-bottom: 3px;
  }}
  .lv-side {{
    display: flex;
    flex-direction: column;
    line-height: 1.2;
  }}
  .lv-side.right {{ text-align: right; }}
  .lv-score {{ font-weight: 700; color: #0f172a; }}
  .lv-proj {{ color: #0369a1; font-weight: 600; font-size: 10px; }}
  .lv-done {{ color: #15803d; font-weight: 700; font-size: 10px; }}
  .lv-center {{
    font-size: 9.5px;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    color: #64748b;
    text-align: center;
  }}
  .lv-center.fin {{ color: #15803d; }}
  .lv-bar-wrap {{
    display: flex;
    align-items: center;
    gap: 5px;
  }}
  .lv-wp-lbl {{
    font-size: 10px;
    font-weight: 800;
    min-width: 34px;
    color: #0f172a;
  }}
  .lv-wp-lbl.right {{ text-align: right; }}
  .lv-bar {{
    flex: 1;
    height: 6px;
    border-radius: 999px;
    overflow: hidden;
    display: flex;
    background: #e2e8f0;
  }}
  .lv-bar-l {{ background: #0284c7; height: 100%; }}
  .lv-bar-r {{ background: #64748b; height: 100%; }}
  .lv-bar.fin .lv-bar-l {{ background: #16a34a; }}
  .lv-bar.fin .lv-bar-r {{ background: #16a34a; }}

  .pm-r1-wrap {{
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    padding: 8px 10px;
    margin-bottom: 12px;
  }}
  .pm-r1-hdr {{
    font-size: 11px;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: #334155;
    margin-bottom: 6px;
    display: flex;
    justify-content: space-between;
    align-items: center;
  }}
  .pm-r1-hdr span.sub {{
    font-weight: 500;
    text-transform: none;
    letter-spacing: 0;
    color: #64748b;
  }}
  .pm-r1-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(195px, 1fr));
    gap: 6px;
  }}
  .pm-r1-pill {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 4px 8px;
    font-size: 11.5px;
  }}
  .pm-r1-pair {{ font-weight: 700; color: #0f172a; }}
  .pm-r1-prob {{ font-variant-numeric: tabular-nums; font-weight: 700; color: #1d4ed8; white-space: nowrap; margin-left: 6px; }}
  .pm-r1-ml {{ font-weight: 500; color: #64748b; font-size: 10.5px; }}

  @media (max-width: 820px) {{
    .pm-bracket-bar {{ grid-template-columns: repeat(2, 1fr); }}
  }}
</style>
</head>
<body>
  <div class="pm-toolbar">
    <div class="pm-btn-group">
      <button class="pm-btn danger" id="btnReset">Reset Picks</button>
      <button class="pm-btn" id="btnChalk" title="Pick favorite (live proj or PPG) in every unpicked game">Chalk</button>
      <button class="pm-btn" id="btnBestRec" title="Pick better current record in every unpicked game">Best Record</button>
      <button class="pm-btn" id="btnFillAvg" title="Fill blank score inputs with live projections (active week) or 2026 PPG">Fill Proj Scores</button>
      <button class="pm-btn" id="btnRand" title="Randomize all non-final remaining game winners">Randomize</button>
    </div>
    <div class="pm-btn-group">
      <div class="pm-seg" title="How unpicked games are simulated">
        <button id="modeLive" class="live-tab" style="display:none;">Sim: Live ESPN</button>
        <button id="modeCoin" class="active">Sim: Site Default (50/50)</button>
        <button id="modePpg">Sim: PPG-Weighted</button>
      </div>
      <span class="pm-status" id="pmStatus">0 / 0 picked</span>
    </div>
  </div>

  <div class="pm-table-wrap">
    <table class="pm-table">
      <thead>
        <tr>
          <th>Seed</th>
          <th class="left">Team</th>
          <th>Record</th>
          <th>Proj PF</th>
          <th>Playoff Odds (% / ML)</th>
          <th>Bye Odds (% / ML)</th>
          <th>Last Place Game (% / ML)</th>
        </tr>
      </thead>
      <tbody id="pmStandingsBody"></tbody>
    </table>
  </div>

  <div class="pm-bracket-bar" id="pmBracketBar"></div>
  <div class="pm-r1-wrap" id="pmR1Odds" style="display:none;"></div>
  <div class="pm-weeks-grid" id="pmWeeksGrid"></div>

<script>
const DATA = {payload_json};
const TEAMS = DATA.teams;
const GAMES = DATA.games;
const LIVE_META = DATA.live_meta || null;
const HAS_LIVE = !!LIVE_META;
const N_TEAMS = TEAMS.length;
const N_GAMES = GAMES.length;
const PLAYOFF_SPOTS = N_TEAMS >= 10 ? 6 : 4;
const BYE_SPOTS = 2;
const LPG_START = Math.max(1, N_TEAMS - 1);
const N_SIM = 12000;
const LG_MEAN = TEAMS.reduce((a, t) => a + t.ppg, 0) / Math.max(1, N_TEAMS);
const LG_SD = TEAMS.reduce((a, t) => a + t.std, 0) / Math.max(1, N_TEAMS);
function drawCoinScore(teamIdx, rng) {{
  const r = Math.floor(rng() * 3);
  const u = rng();
  if (r === 0) return DATA.szn_min + u * (DATA.szn_max - DATA.szn_min);
  if (r === 1) {{
    const lo = Math.max(30.0, LG_MEAN - 2.0 * LG_SD);
    const hi = LG_MEAN + 2.0 * LG_SD;
    return lo + u * (hi - lo);
  }}
  const lo = Math.max(30.0, TEAMS[teamIdx].ppg - 2.0 * TEAMS[teamIdx].std);
  const hi = TEAMS[teamIdx].ppg + 2.0 * TEAMS[teamIdx].std;
  return lo + u * (hi - lo);
}}

function makeInitialState() {{
  return GAMES.map(gm => {{
    if (HAS_LIVE && gm.live && gm.live.is_final) {{
      const s1 = gm.live.s1_live;
      const s2 = gm.live.s2_live;
      const pk = s1 > s2 ? 1 : (s2 > s1 ? 2 : 3);
      return {{ pick: pk, s1: s1, s2: s2, autoFinal: true }};
    }}
    return {{ pick: 0, s1: null, s2: null, autoFinal: false }};
  }});
}}

function makeCleanState() {{
  return GAMES.map(() => ({{ pick: 0, s1: null, s2: null, autoFinal: false }}));
}}

let state = makeInitialState();
let simMode = HAS_LIVE ? "live" : "coin"; // "live", "coin", "ppg"
let baseline = null;

function mulberry32(a) {{
  return function() {{
    let t = a += 0x6D2B79F5;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  }};
}}

function randNorm(rng) {{
  let u = 0, v = 0;
  while (u === 0) u = rng();
  while (v === 0) v = rng();
  return Math.sqrt(-2.0 * Math.log(u)) * Math.cos(2.0 * Math.PI * v);
}}

function clamp(v, lo, hi) {{
  return v < lo ? lo : (v > hi ? hi : v);
}}

function round5(val) {{
  return Math.round(val / 5.0) * 5;
}}

function probToML(p, isClinched, isElim, blankIfElim) {{
  if (isClinched) return "CLINCHED";
  if (isElim) return blankIfElim ? "" : "ELIM";
  if (p >= 0.9999) return "-100000";
  if (p <= 0.0001) return "+100000";
  const pc = clamp(p, 1.0 / 1001.0, 1000.0 / 1001.0);
  if (Math.abs(pc - 0.5) < 1e-6) return "+100";
  if (pc > 0.5) {{
    const ml = clamp(round5((pc / (1.0 - pc)) * 100.0), 100, 100000);
    return "-" + ml;
  }} else {{
    const ml = clamp(round5(((1.0 - pc) / pc) * 100.0), 100, 100000);
    return "+" + ml;
  }}
}}

function fmtProb(p, isClinched, isElim, blankIfElim) {{
  if (isClinched) return "100.0%*";
  if (isElim) return blankIfElim ? "" : "0.0%*";
  if (p >= 0.9995) return ">99.9%";
  if (p <= 0.0005) return "<0.1%";
  return (p * 100.0).toFixed(1) + "%";
}}

function drawTeamDist(teamIdx, liveInfo, side, rng) {{
  if (simMode === "live" && liveInfo) {{
    const baseLive = side === 1 ? liveInfo.s1_live : liveInfo.s2_live;
    const remCnt = side === 1 ? liveInfo.s1_rem_cnt : liveInfo.s2_rem_cnt;
    if (remCnt === 0) return baseLive;
    const rMean = side === 1 ? liveInfo.s1_rem_mean : liveInfo.s2_rem_mean;
    const rStd = side === 1 ? liveInfo.s1_rem_std : liveInfo.s2_rem_std;
    const minRem = side === 1 ? liveInfo.s1_min_rem : liveInfo.s2_min_rem;
    const remDraw = clamp(rMean + rStd * randNorm(rng), minRem, 200.0);
    return baseLive + remDraw;
  }}
  return clamp(TEAMS[teamIdx].ppg + TEAMS[teamIdx].std * randNorm(rng), 35.0, 240.0);
}}

function drawConditionalScores(gm, forcedWinner, s1Lock, s2Lock, rng) {{
  const i1 = gm.t1, i2 = gm.t2;
  const lv = gm.live || null;

  if (s1Lock !== null && s2Lock !== null) {{
    return [s1Lock, s2Lock];
  }}
  if (s1Lock !== null) {{
    let x2 = drawTeamDist(i2, lv, 2, rng);
    if (forcedWinner === 1 && x2 >= s1Lock) {{
      for (let k = 0; k < 6 && x2 >= s1Lock; k++) x2 = drawTeamDist(i2, lv, 2, rng);
      if (x2 >= s1Lock) x2 = Math.max(0, s1Lock - (1.5 + rng() * 10));
    }} else if (forcedWinner === 2 && x2 <= s1Lock) {{
      for (let k = 0; k < 6 && x2 <= s1Lock; k++) x2 = drawTeamDist(i2, lv, 2, rng);
      if (x2 <= s1Lock) x2 = s1Lock + (1.5 + rng() * 10);
    }}
    return [s1Lock, x2];
  }}
  if (s2Lock !== null) {{
    let x1 = drawTeamDist(i1, lv, 1, rng);
    if (forcedWinner === 1 && x1 <= s2Lock) {{
      for (let k = 0; k < 6 && x1 <= s2Lock; k++) x1 = drawTeamDist(i1, lv, 1, rng);
      if (x1 <= s2Lock) x1 = s2Lock + (1.5 + rng() * 10);
    }} else if (forcedWinner === 2 && x1 >= s2Lock) {{
      for (let k = 0; k < 6 && x1 >= s2Lock; k++) x1 = drawTeamDist(i1, lv, 1, rng);
      if (x1 >= s2Lock) x1 = Math.max(0, s2Lock - (1.5 + rng() * 10));
    }}
    return [x1, s2Lock];
  }}

  let x1 = drawTeamDist(i1, lv, 1, rng);
  let x2 = drawTeamDist(i2, lv, 2, rng);
  if (forcedWinner === 0) return [x1, x2];

  if (forcedWinner === 1) {{
    for (let k = 0; k < 8 && x1 <= x2; k++) {{
      x1 = drawTeamDist(i1, lv, 1, rng);
      x2 = drawTeamDist(i2, lv, 2, rng);
    }}
    if (x1 <= x2) {{
      if (simMode === "live" && lv && lv.s2_rem_cnt === 0) {{
        x1 = x2 + 1.0 + rng() * 6.0;
      }} else if (simMode === "live" && lv && lv.s1_rem_cnt === 0) {{
        x2 = Math.max(lv.s2_live, x1 - (1.0 + rng() * 6.0));
      }} else {{
        const mid = 0.5 * (x1 + x2);
        const gap = 0.35 * Math.abs(x1 - x2) + 2.5 + rng() * 6.0;
        x1 = mid + gap;
        x2 = Math.max(35, mid - gap);
      }}
    }}
  }} else if (forcedWinner === 2) {{
    for (let k = 0; k < 8 && x2 <= x1; k++) {{
      x1 = drawTeamDist(i1, lv, 1, rng);
      x2 = drawTeamDist(i2, lv, 2, rng);
    }}
    if (x2 <= x1) {{
      if (simMode === "live" && lv && lv.s1_rem_cnt === 0) {{
        x2 = x1 + 1.0 + rng() * 6.0;
      }} else if (simMode === "live" && lv && lv.s2_rem_cnt === 0) {{
        x1 = Math.max(lv.s1_live, x2 - (1.0 + rng() * 6.0));
      }} else {{
        const mid = 0.5 * (x1 + x2);
        const gap = 0.35 * Math.abs(x1 - x2) + 2.5 + rng() * 6.0;
        x2 = mid + gap;
        x1 = Math.max(35, mid - gap);
      }}
    }}
  }}
  return [x1, x2];
}}

function stressCheck(targetIdx, mode, curState) {{
  const rng = mulberry32(9001 + targetIdx * 17 + (mode === "win" ? 0 : 500));
  const N_STRESS = 1800;
  let anyPo = false, allPo = true;
  let anyBye = false, allBye = true;
  let anySafeLp = false, allSafeLp = true;

  const baseEffW = TEAMS.map(t => t.w + 0.5 * t.t);
  const effW = new Float64Array(N_TEAMS);
  const pf = new Float64Array(N_TEAMS);
  const score = new Float64Array(N_TEAMS);

  for (let tr = 0; tr < N_STRESS; tr++) {{
    for (let i = 0; i < N_TEAMS; i++) {{
      effW[i] = baseEffW[i];
      pf[i] = TEAMS[i].pf;
    }}
    const biased = tr >= (N_STRESS >> 1);

    for (let g = 0; g < N_GAMES; g++) {{
      const gm = GAMES[g];
      const st = curState[g];
      const i1 = gm.t1, i2 = gm.t2;

      if (st.s1 !== null && st.s2 !== null) {{
        pf[i1] += st.s1;
        pf[i2] += st.s2;
        if (st.s1 > st.s2) effW[i1] += 1;
        else if (st.s2 > st.s1) effW[i2] += 1;
        else {{ effW[i1] += 0.5; effW[i2] += 0.5; }}
        continue;
      }}

      let wChoice = st.pick;
      if (wChoice === 0 && simMode === "live" && gm.live) {{
        // Respect locked mathematical live outcome (e.g. opponent done and trailing below min_rem)
        const lv = gm.live;
        const f1 = lv.s1_live + (lv.s1_rem_cnt > 0 ? lv.s1_min_rem : 0);
        const f2 = lv.s2_live + (lv.s2_rem_cnt > 0 ? lv.s2_min_rem : 0);
        if (lv.s2_rem_cnt === 0 && f1 > lv.s2_live) wChoice = 1;
        else if (lv.s1_rem_cnt === 0 && f2 > lv.s1_live) wChoice = 2;
      }}

      if (wChoice === 0) {{
        if (i1 === targetIdx) wChoice = (mode === "win") ? 1 : 2;
        else if (i2 === targetIdx) wChoice = (mode === "win") ? 2 : 1;
        else if (biased) {{
          const better1 = baseEffW[i1] >= baseEffW[i2];
          let pick1 = (mode === "lose") ? better1 : !better1;
          if (rng() < 0.25) pick1 = !pick1;
          wChoice = pick1 ? 1 : 2;
        }} else {{
          wChoice = rng() < 0.5 ? 1 : 2;
        }}
      }}

      if (wChoice === 1) effW[i1] += 1;
      else if (wChoice === 2) effW[i2] += 1;
      else {{ effW[i1] += 0.5; effW[i2] += 0.5; }}

      const lv = (simMode === "live" && gm.live) ? gm.live : null;
      let p1, p2;
      if (st.s1 !== null) p1 = st.s1;
      else if (lv && lv.s1_rem_cnt === 0) p1 = lv.s1_live;
      else if (lv) p1 = (i1 === targetIdx) ? (mode === "win" ? lv.s1_live + 150 : lv.s1_live + lv.s1_min_rem) : (mode === "win" ? lv.s1_live : lv.s1_live + 150);
      else p1 = (i1 === targetIdx) ? (mode === "win" ? 150 : 0) : (mode === "win" ? 0 : 150);

      if (st.s2 !== null) p2 = st.s2;
      else if (lv && lv.s2_rem_cnt === 0) p2 = lv.s2_live;
      else if (lv) p2 = (i2 === targetIdx) ? (mode === "win" ? lv.s2_live + 150 : lv.s2_live + lv.s2_min_rem) : (mode === "win" ? lv.s2_live : lv.s2_live + 150);
      else p2 = (i2 === targetIdx) ? (mode === "win" ? 150 : 0) : (mode === "win" ? 0 : 150);

      pf[i1] += p1;
      pf[i2] += p2;
    }}

    for (let i = 0; i < N_TEAMS; i++) score[i] = effW[i] * 1e6 + pf[i];
    const tScore = score[targetIdx];
    let rank = 1;
    for (let i = 0; i < N_TEAMS; i++) {{
      if (i !== targetIdx && score[i] > tScore) rank++;
    }}

    const inPo = rank <= PLAYOFF_SPOTS;
    const inBye = rank <= BYE_SPOTS;
    const safeLp = rank < LPG_START;
    if (inPo) anyPo = true; else allPo = false;
    if (inBye) anyBye = true; else allBye = false;
    if (safeLp) anySafeLp = true; else allSafeLp = false;
  }}

  return mode === "win"
    ? {{ canPo: anyPo, canBye: anyBye, canEscapeLp: anySafeLp }}
    : {{ alwaysPo: allPo, alwaysBye: allBye, alwaysSafeLp: allSafeLp }};
}}

function runSimulation(curState) {{
  const rng = mulberry32(20261124);
  const poCnt = new Int32Array(N_TEAMS);
  const byeCnt = new Int32Array(N_TEAMS);
  const lpCnt = new Int32Array(N_TEAMS);
  const sumW = new Float64Array(N_TEAMS);
  const sumPF = new Float64Array(N_TEAMS);
  const sumRank = new Float64Array(N_TEAMS);

  const r1PairCnt = Object.create(null);
  const wArr = new Float64Array(N_TEAMS);
  const pfArr = new Float64Array(N_TEAMS);
  const comp = new Float64Array(N_TEAMS);
  const order = new Int32Array(N_TEAMS);

  let unpickedGames = 0;
  let untypedGames = 0;
  for (let g = 0; g < N_GAMES; g++) {{
    if (curState[g].pick === 0 && (curState[g].s1 === null || curState[g].s2 === null)) unpickedGames++;
    if (curState[g].s1 === null || curState[g].s2 === null) untypedGames++;
  }}

  for (let tr = 0; tr < N_SIM; tr++) {{
    for (let i = 0; i < N_TEAMS; i++) {{
      wArr[i] = TEAMS[i].w + 0.5 * TEAMS[i].t;
      pfArr[i] = TEAMS[i].pf;
      order[i] = i;
    }}

    for (let g = 0; g < N_GAMES; g++) {{
      const gm = GAMES[g];
      const st = curState[g];
      const i1 = gm.t1, i2 = gm.t2;

      let forced = st.pick;
      let sc1, sc2;
      if (simMode === "coin" && st.s1 === null && st.s2 === null) {{
        if (forced === 0) forced = rng() < 0.5 ? 1 : 2;
        sc1 = drawCoinScore(i1, rng);
        sc2 = drawCoinScore(i2, rng);
      }} else {{
        [sc1, sc2] = drawConditionalScores(gm, forced === 3 ? 0 : forced, st.s1, st.s2, rng);
      }}
      pfArr[i1] += sc1;
      pfArr[i2] += sc2;

      if (st.s1 !== null && st.s2 !== null) {{
        if (sc1 > sc2) wArr[i1] += 1;
        else if (sc2 > sc1) wArr[i2] += 1;
        else {{ wArr[i1] += 0.5; wArr[i2] += 0.5; }}
      }} else if (forced === 1) {{
        wArr[i1] += 1;
      }} else if (forced === 2) {{
        wArr[i2] += 1;
      }} else {{
        if (sc1 > sc2) wArr[i1] += 1;
        else if (sc2 > sc1) wArr[i2] += 1;
        else {{ wArr[i1] += 0.5; wArr[i2] += 0.5; }}
      }}
    }}

    for (let i = 0; i < N_TEAMS; i++) comp[i] = wArr[i] * 1e6 + pfArr[i];
    for (let a = 1; a < N_TEAMS; a++) {{
      const key = order[a];
      const kv = comp[key];
      let b = a - 1;
      while (b >= 0 && comp[order[b]] < kv) {{
        order[b + 1] = order[b];
        b--;
      }}
      order[b + 1] = key;
    }}

    for (let r = 0; r < N_TEAMS; r++) {{
      const ti = order[r];
      const rk = r + 1;
      sumRank[ti] += rk;
      sumW[ti] += wArr[ti];
      sumPF[ti] += pfArr[ti];
      if (rk <= PLAYOFF_SPOTS) poCnt[ti]++;
      if (rk <= BYE_SPOTS) byeCnt[ti]++;
      if (rk >= LPG_START) lpCnt[ti]++;
    }}
    if (PLAYOFF_SPOTS === 6 && N_TEAMS >= 6) {{
      const a1 = order[2], b1 = order[5];
      const k1 = a1 < b1 ? (a1 + "-" + b1) : (b1 + "-" + a1);
      r1PairCnt[k1] = (r1PairCnt[k1] || 0) + 1;
      const a2 = order[3], b2 = order[4];
      const k2 = a2 < b2 ? (a2 + "-" + b2) : (b2 + "-" + a2);
      r1PairCnt[k2] = (r1PairCnt[k2] || 0) + 1;
    }}
  }}

  const lockW = new Int32Array(N_TEAMS);
  const lockL = new Int32Array(N_TEAMS);
  const lockT = new Int32Array(N_TEAMS);
  const typedPF = new Float64Array(N_TEAMS);
  for (let g = 0; g < N_GAMES; g++) {{
    const gm = GAMES[g], st = curState[g];
    if (st.s1 !== null) typedPF[gm.t1] += st.s1;
    if (st.s2 !== null) typedPF[gm.t2] += st.s2;
    if (st.pick === 1) {{ lockW[gm.t1]++; lockL[gm.t2]++; }}
    else if (st.pick === 2) {{ lockW[gm.t2]++; lockL[gm.t1]++; }}
    else if (st.pick === 3) {{ lockT[gm.t1]++; lockT[gm.t2]++; }}
  }}

  const allDeterministic = (unpickedGames === 0 && untypedGames === 0);
  const results = [];

  for (let i = 0; i < N_TEAMS; i++) {{
    const poP = poCnt[i] / N_SIM;
    const byeP = byeCnt[i] / N_SIM;
    const lpP = lpCnt[i] / N_SIM;

    let poClinch = false, poElim = false;
    let byeClinch = false, byeElim = false;
    let lpLock = false, lpSafe = false;

    if (allDeterministic) {{
      poClinch = poCnt[i] === N_SIM;
      poElim = poCnt[i] === 0;
      byeClinch = byeCnt[i] === N_SIM;
      byeElim = byeCnt[i] === 0;
      lpLock = lpCnt[i] === N_SIM;
      lpSafe = lpCnt[i] === 0;
    }} else {{
      const needLoseTest = (poCnt[i] === N_SIM || byeCnt[i] === N_SIM || lpCnt[i] === 0);
      const needWinTest = (poCnt[i] === 0 || byeCnt[i] === 0 || lpCnt[i] === N_SIM);
      if (needLoseTest) {{
        const lt = stressCheck(i, "lose", curState);
        if (poCnt[i] === N_SIM && lt.alwaysPo) poClinch = true;
        if (byeCnt[i] === N_SIM && lt.alwaysBye) byeClinch = true;
        if (lpCnt[i] === 0 && lt.alwaysSafeLp) lpSafe = true;
      }}
      if (needWinTest) {{
        const wt = stressCheck(i, "win", curState);
        if (poCnt[i] === 0 && !wt.canPo) poElim = true;
        if (byeCnt[i] === 0 && !wt.canBye) byeElim = true;
        if (lpCnt[i] === N_SIM && !wt.canEscapeLp) lpLock = true;
      }}
    }}

    results.push({{
      idx: i,
      name: TEAMS[i].name,
      curW: TEAMS[i].w,
      curL: TEAMS[i].l,
      curT: TEAMS[i].t,
      lockW: lockW[i],
      lockL: lockL[i],
      lockT: lockT[i],
      expW: sumW[i] / N_SIM,
      expPF: sumPF[i] / N_SIM,
      typedPF: typedPF[i],
      avgRank: sumRank[i] / N_SIM,
      poP, byeP, lpP,
      poClinch, poElim, byeClinch, byeElim, lpLock, lpSafe
    }});
  }}

  if (unpickedGames === 0) {{
    results.sort((a, b) => {{
      const wa = (a.curW + a.lockW) + 0.5 * (a.curT + a.lockT);
      const wb = (b.curW + b.lockW) + 0.5 * (b.curT + b.lockT);
      if (wb !== wa) return wb - wa;
      return b.expPF - a.expPF;
    }});
  }} else {{
    results.sort((a, b) => {{
      if (Math.abs(b.poP - a.poP) > 1e-4) return b.poP - a.poP;
      if (Math.abs(b.byeP - a.byeP) > 1e-4) return b.byeP - a.byeP;
      if (Math.abs(b.expW - a.expW) > 1e-3) return b.expW - a.expW;
      return b.expPF - a.expPF;
    }});
  }}

  const r1Matchups = Object.keys(r1PairCnt)
    .map(k => {{
      const [i1, i2] = k.split("-").map(Number);
      return {{ t1: TEAMS[i1].name, t2: TEAMS[i2].name, p: r1PairCnt[k] / N_SIM }};
    }})
    .filter(m => m.p >= 0.005)
    .sort((a, b) => b.p - a.p);

  return {{ results, r1Matchups, unpickedGames, untypedGames }};
}}

function fmtDelta(curP, baseP, invertColor) {{
  if (baseP === null || baseP === undefined) return "";
  const d = (curP - baseP) * 100.0;
  if (Math.abs(d) < 0.45) return "";
  const sign = d > 0 ? "+" : "";
  const cls = invertColor
    ? (d > 0 ? "delta-bad-up" : "delta-bad-dn")
    : (d > 0 ? "delta-up" : "delta-dn");
  return `<span class="delta ${{cls}}">${{sign}}${{d.toFixed(1)}}%</span>`;
}}

function renderOddsCell(p, baseP, isClinched, isElim, blankIfElim, isLp) {{
  const deltaHtml = fmtDelta(p, baseP, isLp);
  if (isClinched) {{
    const lbl = isLp ? "LOCKED" : "CLINCHED";
    const cls = isLp ? "odds-lp-lock" : "odds-clinched";
    return `<span class="${{cls}}">100.0%* / ${{lbl}}</span>${{deltaHtml}}`;
  }}
  if (isElim) {{
    if (blankIfElim) return deltaHtml ? deltaHtml : "";
    return `<span class="odds-elim">0.0%* / ELIM</span>${{deltaHtml}}`;
  }}
  const pct = fmtProb(p, false, false, false);
  const ml = probToML(p, false, false, false);
  return `<span class="odds-main">${{pct}}</span><span class="odds-ml">(${{ml}})</span>${{deltaHtml}}`;
}}

function fmtWp(wp) {{
  const pct = wp * 100.0;
  if (pct >= 99.95) return "100%";
  if (pct <= 0.05) return "0%";
  if (pct >= 99.0) return ">99%";
  if (pct <= 1.0) return "<1%";
  return Math.round(pct) + "%";
}}

function renderAll() {{
  const sim = runSimulation(state);
  const rows = sim.results;
  const pickedCnt = N_GAMES - sim.unpickedGames;

  const statusEl = document.getElementById("pmStatus");
  statusEl.innerHTML = `<strong>${{pickedCnt}} / ${{N_GAMES}}</strong> locked` +
    (sim.unpickedGames === 0 ? " &middot; <strong>Final Projection</strong>" : "");

  const baseMap = {{}};
  if (baseline) {{
    baseline.results.forEach(r => {{ baseMap[r.idx] = r; }});
  }}

  // 1. Standings Table
  const tbody = document.getElementById("pmStandingsBody");
  let html = "";
  rows.forEach((r, idx) => {{
    const seed = idx + 1;
    let seedCls = "seed-out";
    if (seed <= BYE_SPOTS) seedCls = "seed-bye";
    else if (seed <= PLAYOFF_SPOTS) seedCls = "seed-po";
    else if (seed >= LPG_START) seedCls = "seed-lp";

    let rowCls = "";
    if (seed === BYE_SPOTS) rowCls = "cut-bye";
    else if (seed === PLAYOFF_SPOTS) rowCls = "cut-po";
    else if (seed === LPG_START) rowCls = "cut-lp";

    const totW = r.curW + r.lockW;
    const totL = r.curL + r.lockL;
    const totT = r.curT + r.lockT;
    const recMain = `${{totW}}-${{totL}}${{totT ? "-" + totT : ""}}`;
    const hasLocks = (r.lockW + r.lockL + r.lockT) > 0;
    const recSub = hasLocks
      ? `<span class="rec-sub">(proj ${{r.expW.toFixed(1)}}W)</span>`
      : `<span class="rec-sub">(proj ${{r.expW.toFixed(1)}}W)</span>`;

    const pfHtml = `${{r.expPF.toFixed(1)}}` +
      (r.typedPF > 0 ? `<span class="pf-sub">+${{r.typedPF.toFixed(1)}} locked</span>` : "");

    const b = baseMap[r.idx] || null;
    const poCell = renderOddsCell(r.poP, b ? b.poP : null, r.poClinch, r.poElim, false, false);
    const byeCell = renderOddsCell(r.byeP, b ? b.byeP : null, r.byeClinch, r.byeElim, true, false);
    const lpCell = renderOddsCell(r.lpP, b ? b.lpP : null, r.lpLock, r.lpSafe, true, true);

    html += `<tr class="${{rowCls}}">
      <td><span class="seed-badge ${{seedCls}}">#${{seed}}</span></td>
      <td class="tm-cell">${{r.name}}</td>
      <td><strong>${{recMain}}</strong>${{recSub}}</td>
      <td>${{pfHtml}}</td>
      <td>${{poCell}}</td>
      <td>${{byeCell}}</td>
      <td>${{lpCell}}</td>
    </tr>`;
  }});
  tbody.innerHTML = html;

  // 2. Projected Week 15 Bracket Bar
  const bBar = document.getElementById("pmBracketBar");
  const recStr = (r) => `${{r.curW + r.lockW}}-${{r.curL + r.lockL}}${{(r.curT + r.lockT) ? "-" + (r.curT + r.lockT) : ""}}`;
  const tieWarn = (a, b) => {{
    if (!a || !b) return "";
    const wa = (a.curW + a.lockW) + 0.5 * (a.curT + a.lockT);
    const wb = (b.curW + b.lockW) + 0.5 * (b.curT + b.lockT);
    const diff = Math.abs(a.expPF - b.expPF);
    if (sim.unpickedGames === 0 && wa === wb && diff < 35) {{
      return `<div class="bk-tie-warn">PF Tiebreaker: ${{a.name}} +${{diff.toFixed(1)}} over ${{b.name}}</div>`;
    }}
    return "";
  }};

  const r1 = rows[0], r2 = rows[1], r3 = rows[2], r4 = rows[3], r5 = rows[4], r6 = rows[5], r7 = rows[6];
  const r10 = rows[N_TEAMS - 3], r11 = rows[N_TEAMS - 2], r12 = rows[N_TEAMS - 1];

  bBar.innerHTML = `
    <div class="bk-card bk-bye">
      <div class="bk-title">First-Round Byes</div>
      <div class="bk-row"><span><span class="bk-seed">#1</span>${{r1.name}}</span><span class="bk-rec">${{recStr(r1)}} &middot; ${{r1.expPF.toFixed(0)}} PF</span></div>
      <div class="bk-row"><span><span class="bk-seed">#2</span>${{r2.name}}</span><span class="bk-rec">${{recStr(r2)}} &middot; ${{r2.expPF.toFixed(0)}} PF</span></div>
      ${{tieWarn(r2, r3)}}
    </div>
    <div class="bk-card bk-qf">
      <div class="bk-title">Quarterfinal 1 (W15)</div>
      <div class="bk-row"><span><span class="bk-seed">#3</span>${{r3.name}}</span><span class="bk-rec">${{recStr(r3)}} &middot; ${{r3.expPF.toFixed(0)}} PF</span></div>
      <div class="bk-row"><span><span class="bk-seed">#6</span>${{r6.name}}</span><span class="bk-rec">${{recStr(r6)}} &middot; ${{r6.expPF.toFixed(0)}} PF</span></div>
      ${{tieWarn(r6, r7)}}
    </div>
    <div class="bk-card bk-qf">
      <div class="bk-title">Quarterfinal 2 (W15)</div>
      <div class="bk-row"><span><span class="bk-seed">#4</span>${{r4.name}}</span><span class="bk-rec">${{recStr(r4)}} &middot; ${{r4.expPF.toFixed(0)}} PF</span></div>
      <div class="bk-row"><span><span class="bk-seed">#5</span>${{r5.name}}</span><span class="bk-rec">${{recStr(r5)}} &middot; ${{r5.expPF.toFixed(0)}} PF</span></div>
    </div>
    <div class="bk-card bk-lp">
      <div class="bk-title">Last Place Game (W15)</div>
      <div class="bk-row"><span><span class="bk-seed">#${{N_TEAMS - 1}}</span>${{r11.name}}</span><span class="bk-rec">${{recStr(r11)}} &middot; ${{r11.expPF.toFixed(0)}} PF</span></div>
      <div class="bk-row"><span><span class="bk-seed">#${{N_TEAMS}}</span>${{r12.name}}</span><span class="bk-rec">${{recStr(r12)}} &middot; ${{r12.expPF.toFixed(0)}} PF</span></div>
      ${{tieWarn(r10, r11)}}
    </div>
  `;

  // 2b. First-Round Playoff Matchup Odds (QF1 #3v#6 & QF2 #4v#5)
  const r1Box = document.getElementById("pmR1Odds");
  if (r1Box && sim.r1Matchups && sim.r1Matchups.length > 0) {{
    r1Box.style.display = "block";
    const pills = sim.r1Matchups.slice(0, 12).map(m => {{
      const pct = m.p >= 0.9995 ? "100%" : (m.p * 100.0).toFixed(1) + "%";
      const ml = m.p >= 0.9995 ? "LOCKED" : probToML(m.p, false, false, false);
      return `<div class="pm-r1-pill"><span class="pm-r1-pair">${{m.t1}} vs. ${{m.t2}}</span><span class="pm-r1-prob">${{pct}} <span class="pm-r1-ml">(${{ml}})</span></span></div>`;
    }}).join("");
    r1Box.innerHTML = `<div class="pm-r1-hdr"><span>First-Round Playoff Matchup Odds (Week 15)</span><span class="sub">#3 vs #6 &amp; #4 vs #5 pairings (&ge;0.5%)</span></div><div class="pm-r1-grid">${{pills}}</div>`;
  }} else if (r1Box) {{
    r1Box.style.display = "none";
  }}

  // 3. Sync Matchup Cards
  GAMES.forEach((gm, g) => {{
    const st = state[g];
    const card = document.getElementById(`gm_${{g}}`);
    const b1 = document.getElementById(`b1_${{g}}`);
    const b2 = document.getElementById(`b2_${{g}}`);
    const bs = document.getElementById(`bs_${{g}}`);
    const i1 = document.getElementById(`s1_${{g}}`);
    const i2 = document.getElementById(`s2_${{g}}`);

    const isPicked = st.pick !== 0 || st.s1 !== null || st.s2 !== null;
    const isAutoFinal = !!st.autoFinal;
    card.classList.toggle("picked", isPicked && !isAutoFinal);
    card.classList.toggle("is-final", isAutoFinal);

    b1.className = "tm-btn" + (st.pick === 1 ? " win" : (st.pick === 2 ? " lose" : (st.pick === 3 ? " tie" : "")));
    b2.className = "tm-btn" + (st.pick === 2 ? " win" : (st.pick === 1 ? " lose" : (st.pick === 3 ? " tie" : "")));
    bs.className = "sim-btn" + (!isPicked ? " active" : "");

    i1.classList.toggle("has-val", st.s1 !== null && !isAutoFinal);
    i2.classList.toggle("has-val", st.s2 !== null && !isAutoFinal);
    i1.classList.toggle("final-val", isAutoFinal);
    i2.classList.toggle("final-val", isAutoFinal);
    if (document.activeElement !== i1) i1.value = st.s1 !== null ? st.s1 : "";
    if (document.activeElement !== i2) i2.value = st.s2 !== null ? st.s2 : "";

    const strip = document.getElementById(`lv_${{g}}`);
    if (strip && gm.live) {{
      const overridden = (!gm.live.is_final && isPicked) || (gm.live.is_final && !isAutoFinal);
      strip.classList.toggle("overridden", overridden);
    }}
  }});
}}

function buildMatchupsDOM() {{
  const grid = document.getElementById("pmWeeksGrid");
  const weeks = [...new Set(GAMES.map(g => g.wk))].sort((a, b) => a - b);
  let html = "";

  weeks.forEach(wk => {{
    const isLiveWk = HAS_LIVE && LIVE_META.week === wk;
    const wkGames = GAMES.map((gm, idx) => ({{ gm, idx }})).filter(x => x.gm.wk === wk);
    html += `<div class="wk-col ${{isLiveWk ? "wk-live" : ""}}">
      <div class="wk-hdr">
        <span class="wk-title">Week ${{wk}}${{isLiveWk ? ' <span class="live-pill">LIVE ESPN</span>' : ""}}</span>
        <div class="wk-hdr-actions">
          ${{isLiveWk ? `<button class="wk-clear apply-proj" id="btnApplyLiveProj" title="Copy ESPN live projections into active score boxes">Apply Proj</button>` : ""}}
          <button class="wk-clear" data-wk="${{wk}}">${{isLiveWk ? "Reset W" + wk : "Clear W" + wk}}</button>
        </div>
      </div>`;

    wkGames.forEach(({{ gm, idx }}) => {{
      const t1 = TEAMS[gm.t1], t2 = TEAMS[gm.t2];
      const lv = gm.live || null;
      const ph1 = lv ? lv.s1_proj.toFixed(1) : t1.ppg.toFixed(0);
      const ph2 = lv ? lv.s2_proj.toFixed(1) : t2.ppg.toFixed(0);

      let liveStripHtml = "";
      if (lv) {{
        const l1Sub = lv.s1_rem_cnt === 0
          ? `<span class="lv-done">Done</span>`
          : `<span class="lv-proj">Proj ${{lv.s1_proj.toFixed(1)}} &middot; ${{lv.s1_rem_cnt}} left</span>`;
        const l2Sub = lv.s2_rem_cnt === 0
          ? `<span class="lv-done">Done</span>`
          : `<span class="lv-proj">Proj ${{lv.s2_proj.toFixed(1)}} &middot; ${{lv.s2_rem_cnt}} left</span>`;
        const w1Pct = Math.max(0, Math.min(100, lv.wp1 * 100));
        const w2Pct = 100 - w1Pct;

        liveStripHtml = `<div class="lv-strip" id="lv_${{idx}}">
          <div class="lv-meta">
            <div class="lv-side"><span class="lv-score">${{lv.s1_live.toFixed(1)}}</span>${{l1Sub}}</div>
            <div class="lv-center ${{lv.is_final ? "fin" : ""}}">${{lv.is_final ? "FINAL" : "LIVE"}}</div>
            <div class="lv-side right"><span class="lv-score">${{lv.s2_live.toFixed(1)}}</span>${{l2Sub}}</div>
          </div>
          <div class="lv-bar-wrap">
            <span class="lv-wp-lbl">${{fmtWp(lv.wp1)}}</span>
            <div class="lv-bar ${{lv.is_final ? "fin" : ""}}">
              <div class="lv-bar-l" style="width:${{w1Pct.toFixed(1)}}%"></div>
              <div class="lv-bar-r" style="width:${{w2Pct.toFixed(1)}}%"></div>
            </div>
            <span class="lv-wp-lbl right">${{fmtWp(lv.wp2)}}</span>
          </div>
        </div>`;
      }}

      html += `<div class="gm-card" id="gm_${{idx}}">
        <div class="gm-row">
          <button class="tm-btn" id="b1_${{idx}}" data-g="${{idx}}" data-side="1">
            <span class="t-nm">${{t1.name}}</span>
            <span class="t-rc">${{t1.w}}-${{t1.l}}</span>
          </button>
          <input class="sc-in" id="s1_${{idx}}" data-g="${{idx}}" data-side="1" type="number" step="0.01" min="0" max="400" placeholder="${{ph1}}" title="Score for ${{t1.name}}" />
          <button class="sim-btn active" id="bs_${{idx}}" data-g="${{idx}}" data-side="0" title="${{lv ? 'Reset to Live Sim' : 'Reset game to Sim'}}">${{lv ? "Live" : "Sim"}}</button>
          <input class="sc-in" id="s2_${{idx}}" data-g="${{idx}}" data-side="2" type="number" step="0.01" min="0" max="400" placeholder="${{ph2}}" title="Score for ${{t2.name}}" />
          <button class="tm-btn" id="b2_${{idx}}" data-g="${{idx}}" data-side="2">
            <span class="t-nm">${{t2.name}}</span>
            <span class="t-rc">${{t2.w}}-${{t2.l}}</span>
          </button>
        </div>
        ${{liveStripHtml}}
      </div>`;
    }});
    html += `</div>`;
  }});

  grid.innerHTML = html;

  // Bind winner / sim buttons
  grid.querySelectorAll(".tm-btn, .sim-btn").forEach(btn => {{
    btn.addEventListener("click", () => {{
      const g = parseInt(btn.dataset.g, 10);
      const side = parseInt(btn.dataset.side, 10);
      const st = state[g];
      if (side === 0) {{
        st.pick = 0; st.s1 = null; st.s2 = null; st.autoFinal = false;
      }} else {{
        st.autoFinal = false;
        if (st.pick === side && st.s1 === null && st.s2 === null) {{
          st.pick = 0;
        }} else {{
          st.pick = side;
          if (st.s1 !== null && st.s2 !== null) {{
            if ((side === 1 && st.s1 <= st.s2) || (side === 2 && st.s2 <= st.s1)) {{
              st.s1 = null; st.s2 = null;
            }}
          }}
        }}
      }}
      renderAll();
    }});
  }});

  // Bind score inputs
  let scoreTimer = null;
  grid.querySelectorAll(".sc-in").forEach(inp => {{
    inp.addEventListener("input", () => {{
      const g = parseInt(inp.dataset.g, 10);
      const side = parseInt(inp.dataset.side, 10);
      const st = state[g];
      st.autoFinal = false;
      const raw = inp.value.trim();
      const val = raw === "" ? null : parseFloat(raw);
      const cleanVal = (val !== null && !isNaN(val) && val >= 0) ? val : null;

      if (side === 1) st.s1 = cleanVal; else st.s2 = cleanVal;

      if (st.s1 !== null && st.s2 !== null) {{
        if (st.s1 > st.s2) st.pick = 1;
        else if (st.s2 > st.s1) st.pick = 2;
        else st.pick = 3;
      }} else if (st.s1 === null && st.s2 === null && st.pick === 3) {{
        st.pick = 0;
      }}

      clearTimeout(scoreTimer);
      scoreTimer = setTimeout(renderAll, 90);
    }});
  }});

  // Clear / Reset Week buttons
  grid.querySelectorAll(".wk-clear[data-wk]").forEach(btn => {{
    btn.addEventListener("click", () => {{
      const wk = parseInt(btn.dataset.wk, 10);
      const fresh = makeInitialState();
      GAMES.forEach((gm, g) => {{
        if (gm.wk === wk) state[g] = fresh[g];
      }});
      renderAll();
    }});
  }});

  // Apply Live ESPN projections into active-week score boxes
  const applyProjBtn = document.getElementById("btnApplyLiveProj");
  if (applyProjBtn) {{
    applyProjBtn.addEventListener("click", () => {{
      GAMES.forEach((gm, g) => {{
        if (gm.live && !gm.live.is_final) {{
          const s1 = Number(gm.live.s1_proj.toFixed(2));
          const s2 = Number(gm.live.s2_proj.toFixed(2));
          state[g].s1 = s1;
          state[g].s2 = s2;
          state[g].pick = s1 > s2 ? 1 : (s2 > s1 ? 2 : 3);
          state[g].autoFinal = false;
        }}
      }});
      renderAll();
    }});
  }}
}}

// Show Live ESPN toggle button when live data is loaded
const modeLiveBtn = document.getElementById("modeLive");
const modePpgBtn = document.getElementById("modePpg");
const modeCoinBtn = document.getElementById("modeCoin");
if (HAS_LIVE) {{
  modeLiveBtn.style.display = "inline-block";
  modeLiveBtn.classList.add("active");
  modePpgBtn.classList.remove("active");
  modeCoinBtn.classList.remove("active");
}}

function computePreLiveBaseline() {{
  const prevMode = simMode;
  simMode = "coin";
  const b = runSimulation(makeCleanState());
  simMode = prevMode;
  return b;
}}

function setSimMode(newMode) {{
  if (simMode === newMode) return;
  simMode = newMode;
  modeLiveBtn.classList.toggle("active", newMode === "live");
  modePpgBtn.classList.toggle("active", newMode === "ppg");
  modeCoinBtn.classList.toggle("active", newMode === "coin");
  baseline = (newMode === "live") ? computePreLiveBaseline() : runSimulation(makeCleanState());
  renderAll();
}}

modeLiveBtn.addEventListener("click", () => setSimMode("live"));
modePpgBtn.addEventListener("click", () => setSimMode("ppg"));
modeCoinBtn.addEventListener("click", () => setSimMode("coin"));

// Toolbar buttons
document.getElementById("btnReset").addEventListener("click", () => {{
  state = makeInitialState();
  renderAll();
}});

document.getElementById("btnChalk").addEventListener("click", () => {{
  GAMES.forEach((gm, g) => {{
    if (state[g].pick === 0 && state[g].s1 === null && state[g].s2 === null) {{
      if (simMode === "live" && gm.live) {{
        state[g].pick = gm.live.s1_proj >= gm.live.s2_proj ? 1 : 2;
      }} else {{
        state[g].pick = TEAMS[gm.t1].ppg >= TEAMS[gm.t2].ppg ? 1 : 2;
      }}
    }}
  }});
  renderAll();
}});

document.getElementById("btnBestRec").addEventListener("click", () => {{
  GAMES.forEach((gm, g) => {{
    if (state[g].pick === 0 && state[g].s1 === null && state[g].s2 === null) {{
      const t1 = TEAMS[gm.t1], t2 = TEAMS[gm.t2];
      const w1 = t1.w + 0.5 * t1.t, w2 = t2.w + 0.5 * t2.t;
      state[g].pick = (w1 > w2 || (w1 === w2 && t1.pf >= t2.pf)) ? 1 : 2;
    }}
  }});
  renderAll();
}});

document.getElementById("btnFillAvg").addEventListener("click", () => {{
  GAMES.forEach((gm, g) => {{
    const st = state[g];
    if (st.autoFinal) return;
    if (st.s1 === null) st.s1 = Number((gm.live ? gm.live.s1_proj : TEAMS[gm.t1].ppg).toFixed(1));
    if (st.s2 === null) st.s2 = Number((gm.live ? gm.live.s2_proj : TEAMS[gm.t2].ppg).toFixed(1));
    st.pick = st.s1 > st.s2 ? 1 : (st.s2 > st.s1 ? 2 : 3);
  }});
  renderAll();
}});

document.getElementById("btnRand").addEventListener("click", () => {{
  GAMES.forEach((gm, g) => {{
    if (state[g].autoFinal) return;
    state[g].s1 = null;
    state[g].s2 = null;
    state[g].pick = Math.random() < 0.5 ? 1 : 2;
  }});
  renderAll();
}});

// Initial boot: always anchor baseline to clean pre-live Site Default (50/50) so Live ESPN pull shows odds movement
buildMatchupsDOM();
baseline = HAS_LIVE ? computePreLiveBaseline() : runSimulation(makeCleanState());
renderAll();
</script>
</body>
</html>
"""

    components.html(html, height=iframe_height, scrolling=True)
