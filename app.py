import streamlit as st
import pandas as pd
import os
import gc

# ================= FAST SIDECAR PICKLE CACHE FOR EXCEL READS =================
import hashlib as _hashlib
_ORIG_READ_EXCEL = pd.read_excel

def _cached_read_excel(io, *args, **kwargs):
    if isinstance(io, str) and not kwargs.get("nrows"):
        sh_name = kwargs.get("sheet_name", args[0] if args else 0)
        safe_name = str(sh_name).replace(" ", "_")
        fast_file = f"cloud_cache_{safe_name}.pkl"
        if os.path.exists(fast_file):
            df_res = pd.read_pickle(fast_file)
            # Mimic pandas header=1 behavior on the pre-cached dataframe
            hdr = kwargs.get("header", 0)
            if hdr == 1:
                df_res.columns = df_res.iloc[0]
                df_res = df_res[1:].reset_index(drop=True)
            return df_res
    return _ORIG_READ_EXCEL(io, *args, **kwargs)

pd.read_excel = _cached_read_excel

import draft_tab
import players_tab
import transactions_tab
import deadball_tab

st.set_page_config(page_title="DFFL Reference", layout="wide")

# ================= UI & FORMATTING HELPERS =================
def render_html_table(df, highlight_fn=None, left_align_cols=None, max_width=None):
    if df is None or df.empty:
        return
    df = df.loc[:, ~df.columns.duplicated()].reset_index(drop=True).copy()
    styler = df.style.hide(axis='index')
    styler = styler.set_properties(**{
        'text-align': 'center',
        'padding': '7px 10px',
        'border': '1px solid #e2e8f0',
        'white-space': 'nowrap',
        'font-size': '13.5px',
        'line-height': '1.3'
    })
    if left_align_cols:
        valid_cols = [c for c in left_align_cols if c in df.columns]
        if valid_cols:
            styler = styler.set_properties(subset=valid_cols, **{
                'text-align': 'left',
                'white-space': 'normal',
                'min-width': '160px',
                'max-width': '340px',
                'line-height': '1.35'
            })
    if highlight_fn:
        styler = styler.apply(highlight_fn, axis=1)

    styled_html = styler.set_table_styles([
        {'selector': 'th', 'props': [
            ('text-align', 'center'),
            ('padding', '8px 10px'),
            ('border', '1px solid #cbd5e1'),
            ('background-color', '#f8fafc'),
            ('color', '#0f172a'),
            ('font-weight', '700'),
            ('font-size', '13px'),
            ('white-space', 'nowrap')
        ]},
        {'selector': 'tbody tr:nth-child(even)', 'props': [('background-color', '#fcfcfd')]},
        {'selector': 'table', 'props': [
            ('width', '100%'),
            ('border-collapse', 'collapse'),
            ('margin', '0')
        ]}
    ]).to_html()

    mw_style = f"max-width: {max_width}; " if max_width else "width: 100%; "
    wrapper_html = (
        "<style>"
        ".dffl-tbl-wrap { overflow-x: auto; -webkit-overflow-scrolling: touch; "
        "margin: 6px 0 18px 0; border: 1px solid #e2e8f0; border-radius: 8px; background: #fff; }"
        ".dffl-tbl-wrap table { width: 100%; border-collapse: collapse; }"
        "@media (max-width: 768px) {"
        "  .dffl-tbl-wrap th, .dffl-tbl-wrap td { padding: 5px 7px !important; font-size: 12px !important; }"
        "  .dffl-tbl-wrap td:first-child, .dffl-tbl-wrap th:first-child { "
        "    position: sticky; left: 0; background-color: #f8fafc; z-index: 1; border-right: 2px solid #cbd5e1 !important; "
        "  }"
        "}"
        "</style>"
        f'<div class="dffl-tbl-wrap" style="{mw_style}">{styled_html}</div>'
    )
    st.markdown(wrapper_html, unsafe_allow_html=True)

def format_ordinal(val):
    if pd.isna(val) or val == "" or str(val).strip() == "":
        return ""
    try:
        n = int(float(val))
        suffix = 'th' if 11 <= (n % 100) <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')
        return f"{n}{suffix}"
    except Exception:
        return str(val)

def format_ranges(nums):
    try:
        clean_nums = sorted(list({int(x) for x in nums if pd.notnull(x)}))
    except Exception:
        return ""
    if len(clean_nums) == 0:
        return ""
    ranges = []
    start = clean_nums[0]
    end = clean_nums[0]
    for n in clean_nums[1:]:
        if n == end + 1:
            end = n
        else:
            ranges.append(f"{start}-{end}" if start != end else f"{start}")
            start = n
            end = n
    ranges.append(f"{start}-{end}" if start != end else f"{start}")
    return ", ".join(ranges)

def apply_competition_rank(df, score_col, round_digits=2):
    if df.empty or score_col not in df.columns:
        return df
    ranks = []
    prev_val = None
    current_rank = 1
    for i, val in enumerate(df[score_col]):
        if pd.isna(val):
            ranks.append("")
            continue
        val_key = round(float(val), round_digits) if round_digits is not None and isinstance(val, (int, float)) else val
        if i == 0:
            ranks.append(str(current_rank))
            prev_val = val_key
        else:
            if val_key == prev_val:
                ranks.append("")
            else:
                current_rank = i + 1
                ranks.append(str(current_rank))
                prev_val = val_key
    df['Rank'] = ranks
    return df

def slice_top_n_with_ties(df, score_col, n, round_digits=2):
    if df.empty or len(df) <= n or score_col not in df.columns:
        return df.reset_index(drop=True)
    df_r = df.reset_index(drop=True)
    cutoff_val = df_r.iloc[n - 1][score_col]
    if pd.isna(cutoff_val):
        return df_r.head(n).reset_index(drop=True)
    c_key = round(float(cutoff_val), round_digits) if round_digits is not None and isinstance(cutoff_val, (int, float)) else cutoff_val
    end_idx = n
    while end_idx < len(df_r):
        v = df_r.iloc[end_idx][score_col]
        if pd.isna(v):
            break
        v_key = round(float(v), round_digits) if round_digits is not None and isinstance(v, (int, float)) else v
        if v_key == c_key:
            end_idx += 1
        else:
            break
    return df_r.iloc[:end_idx].reset_index(drop=True)

NFL_32_DEFENSES = [
    ("Arizona Cardinals", ["CARDINALS"], ["ARI"]),
    ("Atlanta Falcons", ["FALCONS"], ["ATL"]),
    ("Baltimore Ravens", ["RAVENS"], ["BAL"]),
    ("Buffalo Bills", ["BILLS"], ["BUF"]),
    ("Carolina Panthers", ["PANTHERS"], ["CAR"]),
    ("Chicago Bears", ["BEARS"], ["CHI"]),
    ("Cincinnati Bengals", ["BENGALS"], ["CIN"]),
    ("Cleveland Browns", ["BROWNS"], ["CLE"]),
    ("Dallas Cowboys", ["COWBOYS"], ["DAL"]),
    ("Denver Broncos", ["BRONCOS"], ["DEN"]),
    ("Detroit Lions", ["LIONS"], ["DET"]),
    ("Green Bay Packers", ["PACKERS"], ["GB"]),
    ("Houston Texans", ["TEXANS"], ["HOU"]),
    ("Indianapolis Colts", ["COLTS"], ["IND"]),
    ("Jacksonville Jaguars", ["JAGUARS"], ["JAX", "JAC"]),
    ("Kansas City Chiefs", ["CHIEFS"], ["KC"]),
    ("Las Vegas Raiders", ["RAIDERS"], ["LV", "OAK"]),
    ("Los Angeles Chargers", ["CHARGERS"], ["LAC", "SD"]),
    ("Los Angeles Rams", ["RAMS"], ["LAR", "LA", "STL"]),
    ("Miami Dolphins", ["DOLPHINS"], ["MIA"]),
    ("Minnesota Vikings", ["VIKINGS"], ["MIN"]),
    ("New England Patriots", ["PATRIOTS"], ["NE"]),
    ("New Orleans Saints", ["SAINTS"], ["NO"]),
    ("New York Giants", ["GIANTS", "NYG"], ["NYG"]),
    ("New York Jets", ["JETS", "NYJ"], ["NYJ"]),
    ("Philadelphia Eagles", ["EAGLES"], ["PHI"]),
    ("Pittsburgh Steelers", ["STEELERS"], ["PIT"]),
    ("San Francisco 49ers", ["49ERS"], ["SF"]),
    ("Seattle Seahawks", ["SEAHAWKS"], ["SEA"]),
    ("Tampa Bay Buccaneers", ["BUCCANEERS", "BUCS"], ["TB"]),
    ("Tennessee Titans", ["TITANS"], ["TEN"]),
    ("Washington Commanders", ["COMMANDERS", "REDSKINS", "FOOTBALL TEAM"], ["WAS", "WSH"]),
]

NFL_ABBR_TO_FULL = {
    'ARI': 'Arizona Cardinals', 'ATL': 'Atlanta Falcons', 'BAL': 'Baltimore Ravens',
    'BUF': 'Buffalo Bills', 'CAR': 'Carolina Panthers', 'CHI': 'Chicago Bears',
    'CIN': 'Cincinnati Bengals', 'CLE': 'Cleveland Browns', 'DAL': 'Dallas Cowboys',
    'DEN': 'Denver Broncos', 'DET': 'Detroit Lions', 'GB': 'Green Bay Packers',
    'HOU': 'Houston Texans', 'IND': 'Indianapolis Colts', 'JAX': 'Jacksonville Jaguars',
    'JAC': 'Jacksonville Jaguars', 'KC': 'Kansas City Chiefs', 'LV': 'Las Vegas Raiders',
    'OAK': 'Las Vegas Raiders', 'LAC': 'Los Angeles Chargers', 'SD': 'Los Angeles Chargers',
    'LAR': 'Los Angeles Rams', 'LA': 'Los Angeles Rams', 'STL': 'Los Angeles Rams',
    'MIA': 'Miami Dolphins', 'MIN': 'Minnesota Vikings', 'NE': 'New England Patriots',
    'NO': 'New Orleans Saints', 'NYG': 'New York Giants', 'NYJ': 'New York Jets',
    'PHI': 'Philadelphia Eagles', 'PIT': 'Pittsburgh Steelers', 'SF': 'San Francisco 49ers',
    'SEA': 'Seattle Seahawks', 'TB': 'Tampa Bay Buccaneers', 'TEN': 'Tennessee Titans',
    'WAS': 'Washington Commanders', 'WSH': 'Washington Commanders'
}

ALL_32_NFL_TEAMS = sorted(list(set(NFL_ABBR_TO_FULL.values())))

def get_unstarted_defenses(dst_df, name_col):
    started = set()
    if not dst_df.empty:
        for _, r in dst_df.iterrows():
            p_name = str(r[name_col]).upper()
            nfl_t = str(r.get('NFL_Team_Clean', '')).upper().strip()
            for full_name, nicks, abbrs in NFL_32_DEFENSES:
                if (nfl_t and nfl_t in abbrs) or any(nick in p_name for nick in nicks):
                    started.add(full_name)
    return [team[0] for team in NFL_32_DEFENSES if team[0] not in started]

def _file_mtime(path):
    return os.path.getmtime(path) if os.path.exists(path) else 0.0

# ================= DATA LOADERS =================
@st.cache_data(show_spinner=False)
def load_box_scores(_mtime_main=0.0, _mtime_pkl=0.0):
    if os.environ.get("DFFL_REBUILD_CACHE") != "1" and os.path.exists("cloud_cache_Box_Scores.pkl"):
        try:
            return pd.read_pickle("cloud_cache_Box_Scores.pkl")
        except Exception:
            pass
    dfs = []
    try:
        df_main = pd.read_excel("espn_fantasy_complete_stats_2017_2026.xlsx", sheet_name="Box_Scores", engine="openpyxl")
        dfs.append(df_main)
    except Exception:
        pass

    try:
        df_18 = pd.read_excel("reconstructed_2018_box_scores.xlsx", sheet_name="Box_Scores_2018", engine="openpyxl")
        if not df_18.empty:
            if dfs:
                s_str = dfs[0]['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
                dfs[0] = dfs[0][s_str != '2018'].copy()
            dfs.append(df_18)
    except Exception:
        pass

    try:
        df_17 = pd.read_excel("reconstructed_2017_box_scores.xlsx", sheet_name="Box_Scores_2017", engine="openpyxl")
        if not df_17.empty:
            if dfs:
                s_str = dfs[0]['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
                dfs[0] = dfs[0][s_str != '2017'].copy()
            dfs.append(df_17)
    except Exception:
        pass

    if not dfs:
        return pd.DataFrame()

    df = pd.concat(dfs, ignore_index=True)
    del dfs
    gc.collect()

    # 1. Coalesce text columns across both files
    def coalesce_text(target, candidates):
        cols = [c for c in candidates if c in df.columns]
        if not cols:
            return
        res = pd.Series(index=df.index, dtype=object)
        for c in cols:
            s = df[c].dropna().astype(str).str.strip()
            s = s[~s.isin(['', 'nan', 'None', 'NaN'])]
            res = res.combine_first(s)
        df[target] = res.fillna('')

    coalesce_text('Player_Name', ['Player_Name', 'Player'])
    coalesce_text('Slot', ['Slot', 'Lineup_Slot'])
    coalesce_text('Position', ['Position', 'Pos'])
    coalesce_text('Pro_Team', ['Pro_Team', 'NFL_Team', 'ProTeam', 'NFL', 'Team_Abbrev', 'Team_Abbr', 'Pro_Team_Abbrev', 'Pro Team', 'NFL Team', 'Player_Team'])

    # Fill 2018 undrafted waiver-pickup NFL teams & normalize 3-letter codes
    nfl_2018_patch = {
        '49ers D/ST': 'SF', 'Adam Humphries': 'TB', 'Albert Wilson': 'MIA', 'Aldrick Rosas': 'NYG',
        'Alfred Blue': 'HOU', 'Alfred Morris': 'SF', 'Andy Dalton': 'CIN', 'Antonio Callaway': 'CLE',
        'Antonio Gates': 'LAC', 'Austin Ekeler': 'LAC', 'Austin Seferian-Jenkins': 'JAX', 'Baker Mayfield': 'CLE',
        'Bears D/ST': 'CHI', 'Bengals D/ST': 'CIN', 'Bills D/ST': 'BUF', 'Blake Bortles': 'JAX',
        'Brandon Marshall': 'SEA', 'Brett Maher': 'DAL', 'Browns D/ST': 'CLE', 'Bruce Ellington': 'HOU',
        'Buccaneers D/ST': 'TB', 'C.J. Uzomah': 'CIN', 'Cairo Santos': 'TB', 'Cameron Brate': 'TB',
        'Chester Rogers': 'IND', 'Chiefs D/ST': 'KC', 'Chris Herndon': 'NYJ', 'Chris Ivory': 'BUF',
        'Christian Kirk': 'ARI', 'Cody Parkey': 'CHI', 'Colts D/ST': 'IND', 'Corey Clement': 'PHI',
        'Cowboys D/ST': 'DAL', 'Curtis Samuel': 'CAR', "D'Onta Foreman": 'HOU', 'Damien Williams': 'KC',
        'Dan Bailey': 'MIN', 'Dante Pettis': 'SF', 'David Moore': 'SEA', 'Dede Westbrook': 'JAX',
        'Dolphins D/ST': 'MIA', 'Donte Moncrief': 'JAX', 'Dustin Hopkins': 'WAS', 'Dwayne Allen': 'NE',
        'Elijah McGuire': 'NYJ', 'Eric Ebron': 'IND', 'Falcons D/ST': 'ATL', 'Frank Gore': 'MIA',
        'George Kittle': 'SF', 'Gerald Everett': 'LAR', 'Giants D/ST': 'NYG', 'Gus Edwards': 'BAL',
        'Ian Thomas': 'CAR', 'Ito Smith': 'ATL', 'Jalen Richard': 'LV', 'Jamaal Charles': 'JAX',
        'Jameis Winston': 'TB', 'James Conner': 'PIT', 'Jared Cook': 'LV', 'Jason Myers': 'NYJ',
        'Jaylen Samuels': 'PIT', 'Jeff Heuerman': 'DEN', 'Jeff Wilson Jr.': 'SF', 'Jermaine Kearse': 'NYJ',
        'Jets D/ST': 'NYJ', 'Johnny Manziel': 'FA', 'Jonnu Smith': 'TEN', 'Josh Adams': 'PHI',
        'Josh Allen': 'BUF', 'Josh Lambo': 'JAX', 'Josh Reynolds': 'LAR', 'Justin Jackson': 'LAC',
        "Ka'imi Fairbairn": 'HOU', 'Keke Coutee': 'HOU', 'Kenjon Barner': 'NE', 'Kyle Juszczyk': 'SF',
        'Lamar Jackson': 'BAL', 'Malcolm Brown': 'LAR', 'Marquez Valdes-Scantling': 'GB', 'Mason Crosby': 'GB',
        'Matt Breida': 'SF', 'Mike Davis': 'SEA', 'Mitchell Trubisky': 'CHI', 'Nick Chubb': 'CLE',
        'Nick Foles': 'PHI', 'Packers D/ST': 'GB', 'Phillip Dorsett': 'NE', 'Phillip Lindsay': 'DEN',
        'Raheem Mostert': 'SF', 'Randy Bullock': 'CIN', 'Redskins D/ST': 'WAS', 'Rhett Ellison': 'NYG',
        'Ricky Seals-Jones': 'ARI', 'Ryan Fitzpatrick': 'TB', 'Ryan Grant': 'IND', 'Ryan Succop': 'TEN',
        'Sam Ficken': 'LAR', 'Seahawks D/ST': 'SEA', 'Steelers D/ST': 'PIT', 'Stevan Ridley': 'PIT',
        'T.J. Yeldon': 'JAX', 'Taylor Gabriel': 'CHI', 'Taywan Taylor': 'TEN', "Tre'Quan Smith": 'NO',
        'Trenton Cannon': 'NYJ', 'Tyler Boyd': 'CIN', 'Tyrell Williams': 'LAC', 'Vance McDonald': 'PIT',
        'Wendell Smallwood': 'PHI', 'Will Dissly': 'SEA', 'Willie Snead IV': 'BAL', 'Zach Zenner': 'DET'
    }
    nfl_norm_map = {'GBP': 'GB', 'KCC': 'KC', 'NOL': 'NO', 'NEP': 'NE', 'SF9': 'SF', 'TBB': 'TB', 'LVR': 'LV', 'WSH': 'WAS'}

    if 'Pro_Team' in df.columns and 'Player_Name' in df.columns:
        df['Pro_Team'] = df.apply(
            lambda r: nfl_2018_patch.get(str(r['Player_Name']).strip(), '') if not str(r['Pro_Team']).strip() else str(r['Pro_Team']).strip(),
            axis=1
        )
        df['Pro_Team'] = df['Pro_Team'].map(lambda x: nfl_norm_map.get(x.upper(), x.upper()) if x else '')
        df['NFL_Team'] = df['Pro_Team']

    # 2. Coalesce numeric stat columns across all naming conventions
    stat_specs = [
        ('Actual_Points', ['Actual_Points', 'Points'], [], []),
        ('Passing_Yards', ['Passing_Yards', 'Pass_Yds', 'Pass_Yards', 'Passing_Yds', 'Passing Yards', 'Pass Yds'], ['pass', 'yd'], []),
        ('Passing_TDs', ['Passing_TDs', 'Pass_TD', 'Pass_TDs', 'Passing_Touchdowns', 'Passing TDs', 'Pass TD', 'Passing_TD'], ['pass', 'td'], ['rush', 'rec', 'def']),
        ('Passing_Interceptions', ['Passing_Interceptions', 'Passing_Int', 'Pass_Int', 'Interceptions', 'INT', 'Pass INT', 'Pass_INT'], ['int'], ['def']),
        ('Rushing_Yards', ['Rushing_Yards', 'Rush_Yds', 'Rush_Yards', 'Rushing_Yds', 'Rushing Yards', 'Rush Yds'], ['rush', 'yd'], []),
        ('Rushing_TDs', ['Rushing_TDs', 'Rush_TD', 'Rush_TDs', 'Rushing_Touchdowns', 'Rushing TDs', 'Rush TD', 'Rushing_TD'], ['rush', 'td'], ['pass', 'rec', 'def']),
        ('Receptions', ['Receptions', 'Rec', 'Catches'], ['rec'], ['yard', 'yd', 'td', 'pass', 'rush', 'def', 'fum', 'int']),
        ('Receiving_Yards', ['Receiving_Yards', 'Rec_Yds', 'Rec_Yards', 'Receiving_Yds', 'Receiving Yards', 'Rec Yds'], ['rec', 'yd'], ['pass', 'rush']),
        ('Receiving_TDs', ['Receiving_TDs', 'Rec_TD', 'Rec_TDs', 'Receiving_Touchdowns', 'Receiving TDs', 'Rec TD', 'Receiving_TD'], ['rec', 'td'], ['pass', 'rush', 'def', 'int', 'fum']),
        ('FGM', ['FGM', 'Field_Goals_Made', 'FG_Made', 'FG'], ['fg'], ['miss', 'att']),
        ('XPM', ['XPM', 'Extra_Points_Made', 'XP_Made', 'XP', 'PAT'], ['xp'], ['miss', 'att']),
        ('Sacks', ['Sacks', 'Sack', 'Def_Sacks', 'Defensive_Sacks'], ['sack'], []),
        ('Def_INT', ['Def_INT', 'Defensive_Interceptions', 'Defensive_Int', 'Def_Interceptions'], ['def', 'int'], []),
        ('Fumbles_Recovered', ['Fumbles_Recovered', 'FR', 'Fum_Rec', 'Def_FR'], ['fum', 'rec'], []),
        ('Def_TD', ['Def_TD', 'Defensive_TDs', 'Def_TDs', 'Defensive_TD'], ['def', 'td'], [])
    ]

    for target_col, exact_list, kws, excl in stat_specs:
        matched_cols = []
        for cand in exact_list:
            cn = cand.lower().replace('_', '').replace(' ', '').replace('/', '').replace('-', '').strip()
            for c in df.columns:
                c_norm = str(c).lower().replace('_', '').replace(' ', '').replace('/', '').replace('-', '').strip()
                if c_norm == cn and c not in matched_cols:
                    matched_cols.append(c)
        if kws:
            for c in df.columns:
                c_str = str(c).lower().replace(' ', '_')
                if all(k in c_str for k in kws):
                    if excl and any(ex in c_str for ex in excl):
                        continue
                    if c not in matched_cols:
                        matched_cols.append(c)
        if matched_cols:
            s_val = pd.Series(index=df.index, dtype=float)
            for c in matched_cols:
                num_s = pd.to_numeric(df[c], errors='coerce')
                s_val = s_val.combine_first(num_s)
            df[target_col] = s_val.fillna(0.0)

    gc.collect()
    return df

@st.cache_data(ttl=86400, show_spinner=False)
def load_nfl_monday_teams():
    lookup = set()
    try:
        url = "https://github.com/nflverse/nflverse-data/releases/download/schedules/schedules.csv"
        sched = pd.read_csv(url, usecols=['season', 'week', 'weekday', 'away_team', 'home_team', 'gameday'])
        mon_mask = sched['weekday'].fillna('').astype(str).str.strip().str.capitalize() == 'Monday'
        if 'gameday' in sched.columns:
            try:
                mon_mask = mon_mask | (pd.to_datetime(sched['gameday']).dt.weekday == 0)
            except Exception:
                pass
        mon_games = sched[mon_mask]
        alias_map = {
            'WSH': 'WAS', 'WAS': 'WSH', 'JAX': 'JAC', 'JAC': 'JAX',
            'OAK': 'LV', 'LV': 'OAK', 'LA': 'LAR', 'LAR': 'LA',
            'SD': 'LAC', 'LAC': 'SD'
        }
        for _, r in mon_games.iterrows():
            s, w = str(r['season']).strip(), int(r['week'])
            for tm_col in ['away_team', 'home_team']:
                tm = str(r[tm_col]).strip().upper()
                lookup.add((s, w, tm))
                if tm in alias_map:
                    lookup.add((s, w, alias_map[tm]))
    except Exception:
        pass
    return lookup

@st.cache_data(show_spinner=False)
def get_game_top_scorers(_box_df, _rows_len=0):
    if _box_df.empty:
        return {}
    slot_c = 'Slot' if 'Slot' in _box_df.columns else ('Lineup_Slot' if 'Lineup_Slot' in _box_df.columns else 'Position')
    name_c = 'Player_Name' if 'Player_Name' in _box_df.columns else 'Player'
    pts_c = 'Actual_Points' if 'Actual_Points' in _box_df.columns else 'Points'

    b_clean = _box_df[[c for c in ['Season', 'Week', 'Team_Name', slot_c, name_c, pts_c] if c in _box_df.columns]].copy()
    b_clean['Season_Str'] = b_clean['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    b_clean['Week_Num'] = pd.to_numeric(b_clean['Week'], errors='coerce').fillna(0).astype(int)
    b_clean['Team_Str'] = b_clean['Team_Name'].astype(str).str.strip()
    b_clean[pts_c] = pd.to_numeric(b_clean[pts_c], errors='coerce').fillna(0)

    starters = b_clean[~b_clean[slot_c].astype(str).str.strip().str.upper().isin(['BE', 'IR', 'BENCH'])]
    top = starters.sort_values(pts_c, ascending=False).drop_duplicates(subset=['Season_Str', 'Week_Num', 'Team_Str'])
    top['Player_Label'] = top.apply(lambda r: f"{r[name_c]} ({r[pts_c]:.1f})", axis=1)
    res = dict(zip(zip(top['Season_Str'], top['Week_Num'], top['Team_Str']), top['Player_Label']))
    del b_clean, starters, top
    gc.collect()
    return res

@st.cache_data(show_spinner=False)
def load_rs_rankings(file_path, teams_list, _games=None):
    try:
        df = pd.read_excel(file_path, sheet_name="All Time W-L", engine="pyxlsb", header=None)
        year_row_idx, team_col_idx = None, None
        for i, row in df.iterrows():
            years_count = sum(
                1 for x in row
                if str(x).replace('.0','').strip().isdigit() and 2010 < int(str(x).replace('.0','').strip()) < 2030
            )
            if years_count >= 3:
                year_row_idx = i
                break
        for j in df.columns:
            if df[j].astype(str).apply(lambda x: x.strip() in teams_list).sum() >= 5:
                team_col_idx = j
                break
        if year_row_idx is not None and team_col_idx is not None:
            headers = [str(x).replace('.0','').strip() for x in df.iloc[year_row_idx]]
            data = df.iloc[year_row_idx+1:].copy()
            data.columns = headers
            team_header = headers[team_col_idx]
            data = data.rename(columns={team_header: 'Team_Name'})
            year_cols = [c for c in data.columns if c.isdigit() and 2010 < int(c) < 2030]
            if year_cols:
                ranks = data[['Team_Name'] + year_cols].melt(id_vars='Team_Name', var_name='Season', value_name='RS_Rank')
                ranks['Season'] = ranks['Season'].astype(str).str.strip()
                ranks['RS_Rank'] = pd.to_numeric(ranks['RS_Rank'], errors='coerce')
                ranks['Team_Name'] = ranks['Team_Name'].astype(str).str.strip()
                ranks = ranks.dropna(subset=['RS_Rank'])
                if not ranks.empty:
                    return ranks
    except Exception:
        pass

    if _games is not None and not _games.empty:
        reg = _games[_games['Game_Type'] == 1].copy()
        if not reg.empty:
            szn_st = reg.groupby(['Season', 'Team_Name']).agg(
                W=('W', 'sum'), L=('L', 'sum'), T=('T', 'sum'), PF=('Actual_Points', 'sum')
            ).reset_index()
            szn_st['Win %'] = (szn_st['W'] / (szn_st['W'] + szn_st['L'] + szn_st['T'])).fillna(0)
            szn_st = szn_st.sort_values(['Season', 'Win %', 'PF'], ascending=[False, False, False])
            szn_st['RS_Rank'] = szn_st.groupby('Season').cumcount() + 1
            res = szn_st[['Season', 'Team_Name', 'RS_Rank']].copy()
            res['Season'] = res['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
            return res

    return pd.DataFrame(columns=['Team_Name', 'Season', 'RS_Rank'])

@st.cache_data(show_spinner=False)
def load_data(_mtime_xlsb=0.0, _mtime_lo=0.0, _mtime_box=0.0):
    file_path = "FantasyOddsModel2026-v1_2.xlsb"
    df = pd.read_excel(file_path, sheet_name="MatchupHistory", engine="pyxlsb")
    df.columns = df.columns.astype(str).str.strip()
    if 'Winner' not in df.columns:
        df = pd.read_excel(file_path, sheet_name="MatchupHistory", engine="pyxlsb", header=1)
        df.columns = df.columns.astype(str).str.strip()
    df = df.loc[:, ~df.columns.duplicated()].copy()

    if os.path.exists("live_override.csv"):
        try:
            _lo = pd.read_csv("live_override.csv")
            if not _lo.empty and "W" in _lo.columns:
                _lo_wins = _lo[_lo["W"] == 1].copy()
                if "Winner" in df.columns and not _lo_wins.empty:
                    df = df[~((df["Year"].astype(str).str.replace(r"\.0$", "", regex=True).str.strip() == "2026") & (pd.to_numeric(df["Matchup Week"], errors="coerce") == 10))]
                    _new_rows = []
                    for _, _r in _lo_wins.iterrows():
                        _nr = {c: None for c in df.columns}
                        for c in df.columns:
                            cs = str(c).strip()
                            if cs == "Year":
                                _nr[c] = 2026
                            elif cs == "Matchup Week":
                                _nr[c] = int(_r.get("Week", 10))
                            elif cs in ["Game Type", "Game_Type", "Type"]:
                                _nr[c] = "Regular Season"
                            elif cs == "Playoff Round":
                                _nr[c] = None
                            elif cs == "Winner":
                                _nr[c] = _r["Team_Name"]
                            elif cs in ["Winner Points", "Winning Score"]:
                                _nr[c] = float(_r["Actual_Points"])
                            elif cs == "Loser":
                                _nr[c] = _r["Opponent_Team_Name"]
                            elif cs in ["Loser Points", "Losing Score"]:
                                _nr[c] = float(_r["Opp_Points"])
                        _new_rows.append(_nr)
                    if _new_rows:
                        df = pd.concat([df, pd.DataFrame(_new_rows)], ignore_index=True)
        except Exception as _e:
            print("Raw MatchupHistory patch error:", _e)

    top2_col = next((c for c in df.columns if 'top' in c.lower() and '2' in c.lower()), None)
    bot2_col = next((c for c in df.columns if 'bottom' in c.lower() and '2' in c.lower()), None)
    base_cols_w = ['Year', 'Matchup Week', 'Playoff Round', 'Game Type', 'Winner', 'Winner Points', 'Loser', 'Loser Points']
    base_cols_l = ['Year', 'Matchup Week', 'Playoff Round', 'Game Type', 'Loser', 'Loser Points', 'Winner', 'Winner Points']
    if top2_col: base_cols_w.append(top2_col); base_cols_l.append(top2_col)
    if bot2_col: base_cols_w.append(bot2_col); base_cols_l.append(bot2_col)

    col_names = ['Season', 'Week', 'Playoff_Round', 'Game_Type_Str', 'Team_Name', 'Actual_Points', 'Opponent_Team_Name', 'Opp_Points']
    if top2_col: col_names.append('Top_2_Game')
    if bot2_col: col_names.append('Bottom_2_Game')

    w_df = df[base_cols_w].copy(); w_df.columns = col_names
    l_df = df[base_cols_l].copy(); l_df.columns = col_names
    games = pd.concat([w_df, l_df], ignore_index=True)
    del df, w_df, l_df

    # Auto-bridge any completed weeks present in Box_Scores that aren't in MatchupHistory (.xlsb) yet
    try:
        b_raw = pd.read_excel("espn_fantasy_complete_stats_2017_2026.xlsx", sheet_name="Box_Scores", engine="openpyxl")
        if not b_raw.empty and "Slot" in b_raw.columns:
            b_raw["Season_Clean"] = b_raw["Season"].astype(str).str.replace(r"\.0$", "", regex=True).str.strip()
            b_raw["Week_Clean"] = pd.to_numeric(b_raw["Week"], errors="coerce").fillna(0).astype(int)
            existing_sw = set(
                zip(
                    games["Season"].astype(str).str.replace(r"\.0$", "", regex=True).str.strip(),
                    pd.to_numeric(games["Week"], errors="coerce").fillna(0).astype(int)
                )
            )
            b_starters = b_raw[~b_raw["Slot"].astype(str).str.strip().str.upper().isin(["BE", "IR", "BENCH"])].copy()
            b_starters["Actual_Points"] = pd.to_numeric(b_starters["Actual_Points"], errors="coerce").fillna(0.0)
            team_wk = b_starters.groupby(
                ["Season_Clean", "Week_Clean", "Game_Type", "Team_Name", "Opponent_Team_Name"], as_index=False
            )["Actual_Points"].sum()

            new_sw_rows = team_wk[~team_wk.apply(lambda r: (r["Season_Clean"], int(r["Week_Clean"])) in existing_sw, axis=1)].copy()
            if not new_sw_rows.empty:
                opp_lookup = dict(
                    zip(
                        zip(new_sw_rows["Season_Clean"], new_sw_rows["Week_Clean"], new_sw_rows["Team_Name"].astype(str).str.strip()),
                        new_sw_rows["Actual_Points"]
                    )
                )
                bridged = []
                for (s_c, w_c), wk_grp in new_sw_rows.groupby(["Season_Clean", "Week_Clean"]):
                    reg_grp = wk_grp[wk_grp["Game_Type"] == 1].sort_values("Actual_Points", ascending=False)
                    top2_teams = set(reg_grp["Team_Name"].astype(str).str.strip().head(2)) if len(reg_grp) >= 4 else set()
                    bot2_teams = set(reg_grp["Team_Name"].astype(str).str.strip().tail(2)) if len(reg_grp) >= 4 else set()

                    for _, r in wk_grp.iterrows():
                        tm_n = str(r["Team_Name"]).strip()
                        opp_n = str(r["Opponent_Team_Name"]).strip()
                        pts_self = round(float(r["Actual_Points"]), 2)
                        pts_opp = round(float(opp_lookup.get((s_c, w_c, opp_n), 0.0)), 2)
                        if pts_self == 0.0 and pts_opp == 0.0:
                            continue
                        gt_code = int(r["Game_Type"]) if pd.notna(r["Game_Type"]) else 1
                        if gt_code == 4 or opp_n.upper() in ("BYE", "NONE", ""):
                            gt_code = 4
                            opp_n = "BYE"
                        _gt_map = {1: "Regular Season", 2: "Playoffs", 3: "Consolation", 4: "Playoff Bye", 5: "Last Place Game"}
                        _pr_map = {1: "None", 2: "Playoffs", 3: "Consolation", 4: "Bye", 5: "Last Place Game"}
                        gt_str = _gt_map.get(gt_code, "Consolation")
                        if gt_code == 2:
                            _s_i = int(s_c) if str(s_c).isdigit() else 2026
                            _w_i = int(w_c)
                            if _s_i >= 2021:
                                pr_str = {15: "Quarterfinals", 16: "Semifinals", 17: "Finals"}.get(_w_i, "Playoffs")
                            else:
                                pr_str = {14: "Quarterfinals", 15: "Semifinals", 16: "Finals"}.get(_w_i, "Playoffs")
                        else:
                            pr_str = _pr_map.get(gt_code, "Consolation")
                        row_dict = {
                            "Season": s_c,
                            "Week": int(w_c),
                            "Playoff_Round": pr_str,
                            "Game_Type_Str": gt_str,
                            "Team_Name": tm_n,
                            "Actual_Points": pts_self,
                            "Opponent_Team_Name": opp_n,
                            "Opp_Points": pts_opp
                        }
                        if top2_col:
                            row_dict["Top_2_Game"] = 1 if (tm_n in top2_teams and opp_n in top2_teams) else 0
                        if bot2_col:
                            row_dict["Bottom_2_Game"] = 1 if (tm_n in bot2_teams and opp_n in bot2_teams) else 0
                        bridged.append(row_dict)
                if bridged:
                    games = pd.concat([games, pd.DataFrame(bridged)], ignore_index=True)
        if 'b_raw' in locals():
            del b_raw
    except Exception:
        pass

    gc.collect()
    games = games.dropna(subset=['Team_Name', 'Actual_Points'])
    games = games[~((games['Actual_Points'] == 0) & (games['Opp_Points'] == 0))]
    games['Season'] = games['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    games = games[games['Team_Name'].str.upper() != 'BYE']

    def map_gt(r):
        gt = str(r.get('Game_Type_Str', '')).strip()
        pr = str(r.get('Playoff_Round', '')).lower()
        opp_u = str(r.get('Opponent_Team_Name', '')).strip().upper()
        if opp_u in ('BYE', 'NONE') or gt in ('Playoff Bye', 'Bye') or 'bye' in pr: return 4
        if gt == 'Last Place Game' or 'last place' in pr: return 5
        if gt == 'Regular Season': return 1
        if gt == 'Consolation' or 'consolation' in pr or '3rd' in pr: return 3
        return 2

    games['Game_Type'] = games.apply(map_gt, axis=1)
    games['Opp_Points'] = pd.to_numeric(games['Opp_Points'], errors='coerce').fillna(0)
    games['W'] = (games['Actual_Points'] > games['Opp_Points']).astype(int)
    games['L'] = (games['Actual_Points'] < games['Opp_Points']).astype(int)
    games['T'] = ((games['Actual_Points'] == games['Opp_Points']) & (games['Actual_Points'] > 0)).astype(int)
    games['Margin'] = (games['Actual_Points'] - games['Opp_Points']).abs().round(2)
    games['Season_Num'] = pd.to_numeric(games['Season'], errors='coerce')
    games['Week_Num'] = pd.to_numeric(games['Week'], errors='coerce')
    max_scores = games.groupby(['Season', 'Week'])['Actual_Points'].transform('max')
    games['Is_Weekly_First'] = (games['Actual_Points'] == max_scores) & (games['Actual_Points'] > 0)
    games['Is_High_Scorer'] = games['Is_Weekly_First'] & (games['Season_Num'] >= 2019)
    return games

def get_detailed_streaks(mgr_df):
    max_w, max_l = 0, 0
    best_w_span, best_l_span = "None", "None"
    curr_w, curr_l = 0, 0
    w_start, l_start = None, None
    prev_season = None

    for _, row in mgr_df.iterrows():
        s = str(row['Season']).replace('.0', '').strip()
        w = row['Week']
        res = row['Result']

        if prev_season is not None and s != prev_season:
            curr_w, curr_l = 0, 0
            w_start, l_start = None, None
        prev_season = s

        game_label = f"{s}, W{w}"
        if res == 'W':
            if curr_w == 0: w_start = game_label
            curr_w += 1
            curr_l = 0
            if curr_w > max_w:
                max_w = curr_w
                best_w_span = f"{w_start} to {game_label}" if curr_w > 1 else w_start
        elif res == 'L':
            if curr_l == 0: l_start = game_label
            curr_l += 1
            curr_w = 0
            if curr_l > max_l:
                max_l = curr_l
                best_l_span = f"{l_start} to {game_label}" if curr_l > 1 else l_start
        else:
            curr_w, curr_l = 0, 0
            w_start, l_start = None, None

    return max_w, best_w_span, max_l, best_l_span

def get_playoff_outcome(playoff_games_for_season):
    if playoff_games_for_season.empty:
        return ""
    rounds = playoff_games_for_season['Playoff_Round'].astype(str).str.strip().str.lower().tolist()
    wins = playoff_games_for_season['W'].tolist()
    is_champ, lost_finals, lost_semis, lost_quarters = False, False, False, False
    for r, w in zip(rounds, wins):
        if r in ['finals', 'championship']:
            if w == 1: is_champ = True
            else: lost_finals = True
        elif 'semi' in r:
            if w == 0: lost_semis = True
        elif 'quarter' in r:
            if w == 0: lost_quarters = True

    if is_champ: return "Champion"
    if lost_finals: return "Lost in Finals"
    if lost_semis: return "Lost in Semifinals"
    if lost_quarters: return "Lost in Quarterfinals"
    return "Made Playoffs"

def get_franchise_playoff_outcome_html(playoff_games_for_season):
    if playoff_games_for_season.empty:
        return ""
    is_champ = False
    loss_finals = None
    loss_semis = None
    loss_quarters = None
    for _, row in playoff_games_for_season.iterrows():
        r = str(row.get('Playoff_Round', '')).strip().lower()
        w = int(row.get('W', 0))
        if r in ['finals', 'championship']:
            if w == 1:
                is_champ = True
            else:
                loss_finals = row
        elif 'semi' in r:
            if w == 0:
                loss_semis = row
        elif 'quarter' in r:
            if w == 0:
                loss_quarters = row

    if is_champ:
        return "🏆 Champion"

    def _fmt_defeat(lbl, r_row):
        opp = str(r_row.get('Opponent_Team_Name', '')).strip()
        opp_pts = float(r_row.get('Opp_Points', 0.0))
        tm_pts = float(r_row.get('Actual_Points', 0.0))
        return f"Defeated in {lbl}<br>by {opp} {opp_pts:.1f} - {tm_pts:.1f}"

    if loss_finals is not None:
        return _fmt_defeat("Finals", loss_finals)
    if loss_semis is not None:
        return _fmt_defeat("Semifinals", loss_semis)
    if loss_quarters is not None:
        return _fmt_defeat("Quarterfinals", loss_quarters)
    return "Made Playoffs"

@st.cache_data
def load_historical_odds_summary_v1():
    import json
    if os.path.exists("historical_odds_summary.json"):
        with open("historical_odds_summary.json", "r", encoding="utf-8") as jf:
            return json.load(jf)
    return []

def display_box_score(b_season, b_week, b_team, box_df, games):
    if box_df.empty:
        st.warning("Player data not found.")
        return
    b_szn_str = str(b_season).replace('.0', '').strip()
    b_wk_int = int(b_week)
    b_team_clean = str(b_team).strip().lower()

    match_mask = (
        (games['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip() == b_szn_str) &
        (games['Week_Num'] == b_wk_int) &
        (games['Team_Name'].astype(str).str.strip().str.lower() == b_team_clean)
    )
    game_info = games[match_mask]

    if not game_info.empty:
        row = game_info.iloc[0]
        opp_name = row['Opponent_Team_Name']
        team_pts = float(row['Actual_Points'])
        opp_pts = float(row['Opp_Points'])
        sel_gt = int(row['Game_Type'])
        sel_szn_num = float(row['Season_Num'])
        sel_gt_str = str(row.get('Game_Type_Str', 'Regular Season')).strip()
    else:
        opp_name, team_pts, opp_pts, sel_gt, sel_szn_num, sel_gt_str = "Unknown", 0.0, 0.0, 1, 2026.0, "Matchup"

    if opp_name.upper() != 'BYE' and opp_name != "Unknown":
        bold_a = "font-weight: 800; color: #111;" if team_pts > opp_pts else "font-weight: 500; color: #555;"
        bold_b = "font-weight: 800; color: #111;" if opp_pts > team_pts else "font-weight: 500; color: #555;"

        mask_a = ((games['Team_Name'] == b_team) & (games['Season'] == b_szn_str) & (games['Game_Type'].isin([1, 2])) & ((games['Game_Type'] < sel_gt) | ((games['Game_Type'] == sel_gt) & (games['Week_Num'] <= b_wk_int))))
        g_a = games[mask_a]
        rec_a_str = f"{g_a['W'].sum()}-{g_a['L'].sum()}" + (f"-{g_a['T'].sum()}" if g_a['T'].sum() > 0 else "")

        mask_b = ((games['Team_Name'] == opp_name) & (games['Season'] == b_szn_str) & (games['Game_Type'].isin([1, 2])) & ((games['Game_Type'] < sel_gt) | ((games['Game_Type'] == sel_gt) & (games['Week_Num'] <= b_wk_int))))
        g_b = games[mask_b]
        rec_b_str = f"{g_b['W'].sum()}-{g_b['L'].sum()}" + (f"-{g_b['T'].sum()}" if g_b['T'].sum() > 0 else "")

        h2h = games[(games['Team_Name'] == b_team) & (games['Opponent_Team_Name'] == opp_name) & (games['Game_Type'].isin([1, 2]))]
        mask_h2h = ((h2h['Season_Num'] < sel_szn_num) | ((h2h['Season_Num'] == sel_szn_num) & (h2h['Game_Type'] < sel_gt)) | ((h2h['Season_Num'] == sel_szn_num) & (h2h['Game_Type'] == sel_gt) & (h2h['Week_Num'] <= b_wk_int)))
        g_h2h = h2h[mask_h2h]
        tw, tl, tt = g_h2h['W'].sum(), g_h2h['L'].sum(), g_h2h['T'].sum()
        h2h_str = f"{b_team} leads {tw}-{tl}" if tw > tl else (f"{opp_name} leads {tl}-{tw}" if tl > tw else f"Series tied {tw}-{tl}")
        if tt > 0: h2h_str += f"-{tt}"
        from urllib.parse import quote as _q_h2h
        h2h_link = f'<a href="?matchup_a={_q_h2h(str(b_team))}&matchup_b={_q_h2h(str(opp_name))}" target="_self" style="color: #2563eb; text-decoration: underline;">{h2h_str}</a>'

        st.markdown(f'''
        <div style="background-color: rgba(128, 128, 128, 0.05); border: 1px solid rgba(128, 128, 128, 0.2); border-radius: 8px; padding: 14px 20px; margin: 10px 0 20px 0; text-align: center;">
            <div style="font-size: 13px; font-weight: 700; color: #6c757d; text-transform: uppercase; margin-bottom: 8px;">{b_szn_str} &bull; Week {b_wk_int} &bull; {sel_gt_str}</div>
            <div style="display: flex; justify-content: center; gap: 50px; margin-bottom: 8px;">
                <div style="min-width: 140px;">
                    <div style="font-size: 18px; font-weight: 700;">{b_team}</div>
                    <div style="font-size: 34px; {bold_a};">{team_pts:.1f}</div>
                    <div style="font-size: 14px; color: #495057;">{rec_a_str}</div>
                </div>
                <div style="min-width: 140px;">
                    <div style="font-size: 18px; font-weight: 700;">{opp_name}</div>
                    <div style="font-size: 34px; {bold_b};">{opp_pts:.1f}</div>
                    <div style="font-size: 14px; color: #495057;">{rec_b_str}</div>
                </div>
            </div>
            <div style="font-size: 13px; font-weight: 600; color: #495057; border-top: 1px solid rgba(128, 128, 128, 0.2); padding-top: 6px; display: inline-block;">H2H through this game: {h2h_link}</div>
        </div>''', unsafe_allow_html=True)
    elif opp_name.upper() == 'BYE':
        st.markdown(f'''
        <div style="background-color: rgba(128, 128, 128, 0.05); border: 1px solid rgba(128, 128, 128, 0.2); border-radius: 8px; padding: 14px 20px; margin: 10px 0 20px 0; text-align: center;">
            <div style="font-size: 13px; font-weight: 700; color: #6c757d; text-transform: uppercase; margin-bottom: 6px;">{b_szn_str} &bull; Week {b_wk_int} &bull; Playoff Bye</div>
            <div style="font-size: 18px; font-weight: 700;">{b_team}</div>
            <div style="font-size: 34px; font-weight: 800;">{team_pts:.1f}</div>
        </div>''', unsafe_allow_html=True)

    _db_szn = box_df['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    _db_wk = pd.to_numeric(box_df['Week'], errors='coerce')
    team_roster = box_df[(_db_szn == b_szn_str) & (_db_wk == b_wk_int) & (box_df['Team_Name'] == b_team)].copy()
    opp_roster = box_df[(_db_szn == b_szn_str) & (_db_wk == b_wk_int) & (box_df['Team_Name'] == opp_name)].copy()

    if team_roster.empty and opp_roster.empty:
        st.info("No player box score details available.")
        return

    def format_roster(df):
        if df.empty: return pd.DataFrame(), pd.DataFrame()
        slot_c = 'Slot' if 'Slot' in df.columns else ('Lineup_Slot' if 'Lineup_Slot' in df.columns else 'Position')
        name_c = 'Player_Name' if 'Player_Name' in df.columns else 'Player'
        pts_c = 'Actual_Points' if 'Actual_Points' in df.columns else 'Points'
        nfl_c = next((c for c in ['Pro_Team', 'NFL_Team', 'ProTeam', 'NFL', 'Team_Abbrev', 'Team_Abbr', 'Pro_Team_Abbrev', 'Pro Team', 'NFL Team'] if c in df.columns), None)
        df['NFL Team'] = df[nfl_c].fillna('').astype(str).str.strip() if nfl_c else ""
        opp_c = next((c for c in ['NFL_Opponent', 'Opponent', 'NFL_Opp', 'Pro_Opp'] if c in df.columns), None)
        df['Opp'] = df[opp_c].fillna('').astype(str).str.strip().replace({'nan': '', 'None': ''}) if opp_c else ""

        def find_sc(cands, fallback_kws=None, fallback_exclude=None):
            for cand in cands:
                cn = str(cand).lower().replace('_', '').replace(' ', '').replace('/', '').replace('-', '').strip()
                for c in df.columns:
                    c_norm = str(c).lower().replace('_', '').replace(' ', '').replace('/', '').replace('-', '').strip()
                    if c_norm == cn:
                        return c
            if fallback_kws:
                for c in df.columns:
                    c_str = str(c).lower().replace(' ', '_')
                    if all(kw in c_str for kw in fallback_kws):
                        if fallback_exclude and any(ex in c_str for ex in fallback_exclude):
                            continue
                        return c
            return None

        c_pyd = find_sc(['Passing_Yards', 'Pass_Yds', 'Pass_Yards', 'Passing_Yds', 'Passing Yards', 'Pass Yds'], fallback_kws=['pass', 'yd'])
        c_ptd = find_sc(['Passing_TDs', 'Pass_TD', 'Pass_TDs', 'Passing_Touchdowns', 'Passing TDs', 'Pass TD'], fallback_kws=['pass', 'td'], fallback_exclude=['rush', 'rec', 'def'])
        c_int = find_sc(['Passing_Interceptions', 'Passing_Int', 'Pass_Int', 'Interceptions', 'INT', 'Pass INT'], fallback_kws=['int'], fallback_exclude=['def'])
        c_ryd = find_sc(['Rushing_Yards', 'Rush_Yds', 'Rush_Yards', 'Rushing_Yds', 'Rushing Yards', 'Rush Yds'], fallback_kws=['rush', 'yd'])
        c_rtd = find_sc(['Rushing_TDs', 'Rush_TD', 'Rush_TDs', 'Rushing_Touchdowns', 'Rushing TDs', 'Rush TD'], fallback_kws=['rush', 'td'], fallback_exclude=['pass', 'rec', 'def'])
        c_rec = find_sc(['Receptions', 'Rec', 'Catches'], fallback_kws=['rec'], fallback_exclude=['yard', 'td', 'pass', 'rush', 'def', 'fum', 'int'])
        c_eyd = find_sc(['Receiving_Yards', 'Rec_Yds', 'Rec_Yards', 'Receiving_Yds', 'Receiving Yards', 'Rec Yds'], fallback_kws=['rec', 'yd'], fallback_exclude=['pass', 'rush'])
        c_etd = find_sc(['Receiving_TDs', 'Rec_TD', 'Rec_TDs', 'Receiving_Touchdowns', 'Receiving TDs', 'Rec TD'], fallback_kws=['rec', 'td'], fallback_exclude=['pass', 'rush', 'def', 'int', 'fum'])
        c_sck = find_sc(['Sacks', 'Sack'])
        c_dint = find_sc(['Defensive_Interceptions', 'Def_INT', 'Defensive_Int'], fallback_kws=['def', 'int'])
        c_fr = find_sc(['Fumbles_Recovered', 'FR', 'Fum_Rec'], fallback_kws=['fum', 'rec'])
        c_dtd = find_sc(['Defensive_TDs', 'Def_TD', 'Def_TDs'], fallback_kws=['def', 'td'])
        c_fgm = find_sc(['Field_Goals_Made', 'FGM', 'FG_Made'], fallback_kws=['fg', 'made'])
        c_xpm = find_sc(['Extra_Points_Made', 'XPM', 'XP_Made'], fallback_kws=['xp', 'made'])

        stat_pairs = [
            (c_pyd, 'Pass Yds'),
            (c_ptd, 'Pass TD'),
            (c_int, 'INT'),
            (c_ryd, 'Rush Yds'),
            (c_rtd, 'Rush TD'),
            (c_rec, 'Rec'),
            (c_eyd, 'Rec Yds'),
            (c_etd, 'Rec TD'),
            (c_sck, 'Sacks'),
            (c_dint, 'Def INT'),
            (c_fr, 'FR'),
            (c_dtd, 'Def TD'),
            (c_fgm, 'FGM'),
            (c_xpm, 'XPM'),
        ]

        def make_blurb(row):
            b = []
            for col, lbl in stat_pairs:
                if col and col in df.columns and pd.notnull(row.get(col)):
                    try:
                        val = float(row[col])
                        if val != 0:
                            v_str = f"{int(val)}" if val.is_integer() else f"{val:.1f}"
                            b.append(f"{v_str} {lbl}")
                    except (ValueError, TypeError):
                        pass
            return ", ".join(b)

        df['Stats'] = df.apply(make_blurb, axis=1)
        slot_order = {'QB': 1, 'RB': 2, 'WR': 3, 'TE': 4, 'RB/WR/TE': 5, 'FLEX': 5, 'D/ST': 6, 'DST': 6, 'K': 7}
        df['sort_val'] = df[slot_c].map(lambda x: slot_order.get(str(x).strip().upper(), 99))
        is_bench = df[slot_c].astype(str).str.strip().str.upper().isin(['BE', 'IR', 'BENCH'])
        starters = df[~is_bench].sort_values(['sort_val', pts_c], ascending=[True, False]).copy()
        bench = df[is_bench].sort_values(pts_c, ascending=False).copy()

        cols = [slot_c, name_c, 'NFL Team', 'Opp', pts_c, 'Stats']
        s_disp = starters[cols].rename(columns={slot_c: 'Slot', name_c: 'Player', pts_c: 'Pts'})
        b_disp = bench[cols].rename(columns={slot_c: 'Slot', name_c: 'Player', pts_c: 'Pts'})
        if not s_disp.empty:
            tot = pd.DataFrame([{'Slot': '', 'Player': 'TOTAL', 'NFL Team': '', 'Opp': '', 'Pts': s_disp['Pts'].sum(), 'Stats': ''}])
            s_disp = pd.concat([s_disp, tot], ignore_index=True)
        s_disp['Pts'] = s_disp['Pts'].apply(lambda x: f"{float(x):.1f}" if pd.notnull(x) and x != '' else "")
        b_disp['Pts'] = b_disp['Pts'].apply(lambda x: f"{float(x):.1f}" if pd.notnull(x) and x != '' else "")
        return s_disp, b_disp

    t_start, t_bench = format_roster(team_roster)
    o_start, o_bench = format_roster(opp_roster)
    hl = lambda r: ['font-weight: bold;' if str(r.get('Player','')).upper() == 'TOTAL' else '' for _ in r.index]

    col_a, col_b = st.columns(2)
    with col_a:
        st.markdown(f"#### {b_team}")
        if not t_start.empty: render_html_table(t_start, hl, left_align_cols=['Stats'])
        if not t_bench.empty:
            st.markdown("**Bench**")
            render_html_table(t_bench, left_align_cols=['Stats'])
    with col_b:
        if opp_name != "Unknown" and opp_name.upper() != 'BYE':
            st.markdown(f"#### {opp_name}")
            if not o_start.empty: render_html_table(o_start, hl, left_align_cols=['Stats'])
            if not o_bench.empty:
                st.markdown("**Bench**")
                render_html_table(o_bench, left_align_cols=['Stats'])

@st.cache_data(ttl=86400, show_spinner=False)
def get_age_records(_box_df, _games, _cache_key=0):
    if _box_df.empty or 'Date_of_Birth' not in _box_df.columns or 'Game_Date' not in _box_df.columns:
        return pd.DataFrame(), pd.DataFrame()

    slot_c = 'Slot' if 'Slot' in _box_df.columns else ('Lineup_Slot' if 'Lineup_Slot' in _box_df.columns else 'Position')
    name_c = 'Player_Name' if 'Player_Name' in _box_df.columns else 'Player'
    pts_c = 'Actual_Points' if 'Actual_Points' in _box_df.columns else 'Points'
    pos_c = 'Position' if 'Position' in _box_df.columns else ('Pos' if 'Pos' in _box_df.columns else slot_c)

    b = _box_df.copy()
    b['Season_Str'] = b['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    b['Week_Num'] = pd.to_numeric(b['Week'], errors='coerce').fillna(0).astype(int)
    b['Team_Str'] = b['Team_Name'].astype(str).str.strip()
    b['Pts_Num'] = pd.to_numeric(b[pts_c], errors='coerce').fillna(0.0)
    b['Pos_Clean'] = b[pos_c].astype(str).str.strip().str.upper()

    # Exclude bench, IR, and D/ST
    is_starter = ~b[slot_c].astype(str).str.strip().str.upper().isin(['BE', 'IR', 'BENCH'])
    is_not_dst = ~b['Pos_Clean'].isin(['D/ST', 'DST', 'DEF', 'DP'])
    b = b[is_starter & is_not_dst].copy()

    # Keep eligible competitive games (Regular Season, Playoffs, Playoff Byes)
    el_g = _games[_games['Game_Type'].isin([1, 2, 4])][
        ['Season', 'Week_Num', 'Team_Name', 'Opponent_Team_Name', 'Game_Type', 'Actual_Points', 'Opp_Points', 'W', 'L', 'T']
    ].drop_duplicates(subset=['Season', 'Week_Num', 'Team_Name']).copy()
    el_g['Season_Str'] = el_g['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    el_g['Team_Str'] = el_g['Team_Name'].astype(str).str.strip()
    el_g = el_g.rename(columns={'Actual_Points': 'Team_Pts', 'Opponent_Team_Name': 'Opp_Mgr'})

    m = pd.merge(
        b[['Season_Str', 'Week_Num', 'Team_Str', name_c, 'Pos_Clean', 'Pts_Num', 'Date_of_Birth', 'Game_Date']],
        el_g[['Season_Str', 'Week_Num', 'Team_Str', 'Opp_Mgr', 'Game_Type', 'Team_Pts', 'Opp_Points', 'W', 'L', 'T']],
        on=['Season_Str', 'Week_Num', 'Team_Str'],
        how='inner'
    )
    if m.empty:
        return pd.DataFrame(), pd.DataFrame()

    gd = pd.to_datetime(m['Game_Date'], errors='coerce')
    dob = pd.to_datetime(m['Date_of_Birth'], errors='coerce')
    m['Age_Days'] = (gd - dob).dt.days
    m = m[m['Age_Days'].notna() & (m['Age_Days'] > 6500) & (m['Age_Days'] < 22000)].copy()
    if m.empty:
        return pd.DataFrame(), pd.DataFrame()

    m['Age_Yrs'] = m['Age_Days'] / 365.25
    m['Season_Num'] = pd.to_numeric(m['Season_Str'], errors='coerce').fillna(0).astype(int)
    m['Game_Date_Str'] = gd.loc[m.index].dt.strftime('%Y-%m-%d')
    m['DOB_Str'] = dob.loc[m.index].dt.strftime('%Y-%m-%d')
    m['Type'] = m['Game_Type'].map({1: 'Regular Season', 2: 'Playoffs', 4: 'Playoff Bye'}).fillna('Other')
    m['Result'] = m.apply(lambda r: 'W' if r['W'] == 1 else ('L' if r['L'] == 1 else ('BYE' if r['Game_Type'] == 4 else 'T')), axis=1)

    def _fmt_age_yd(days_val):
        d = int(round(days_val))
        yrs = int(d // 365.25)
        rem = max(0, int(round(d - yrs * 365.25)))
        return f"{yrs}y {rem}d"

    m['Age_Display'] = m['Age_Days'].apply(_fmt_age_yd)
    m = m.rename(columns={name_c: 'Player', 'Pos_Clean': 'Pos', 'Team_Str': 'Team'})

    # Lineup-level average age (D/ST already excluded; require >= 6 valid starters)
    grp_rows = []
    for (szn_s, wk_i, tm_s), g in m.groupby(['Season_Str', 'Week_Num', 'Team']):
        if len(g) < 6:
            continue
        r0 = g.iloc[0]
        idx_old = g['Age_Days'].idxmax()
        idx_yng = g['Age_Days'].idxmin()
        old_r = g.loc[idx_old]
        yng_r = g.loc[idx_yng]
        grp_rows.append({
            'Season_Str': szn_s,
            'Season_Num': int(r0['Season_Num']),
            'Week_Num': int(wk_i),
            'Team': tm_s,
            'Type': r0['Type'],
            'Opp_Mgr': r0['Opp_Mgr'],
            'Result': r0['Result'],
            'Team_Pts': float(r0['Team_Pts']),
            'Starters_Count': int(len(g)),
            'Avg_Age_Yrs': float(g['Age_Yrs'].mean()),
            'Oldest_Starter': f"{old_r['Player']} ({old_r['Age_Yrs']:.1f})",
            'Youngest_Starter': f"{yng_r['Player']} ({yng_r['Age_Yrs']:.1f})",
        })
    lineup_df = pd.DataFrame(grp_rows)
    return m, lineup_df

@st.cache_data(ttl=86400, show_spinner=False)
def get_drafted_never_dropped_never_started(_box_df, _games, include_active=False):
    import re
    def _norm_p(s):
        s = str(s).lower().strip()
        s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", s)
        s = re.sub(r"[^a-z0-9]", "", s)
        return s

    try:
        d_raw = pd.read_excel("Draft History.xlsx", header=1)
    except Exception:
        return pd.DataFrame()

    d_raw.columns = [str(c).strip() for c in d_raw.columns]
    if "Year" not in d_raw.columns or "Player" not in d_raw.columns:
        return pd.DataFrame()

    d_raw = d_raw.dropna(subset=["Year", "Team", "Player"]).copy()
    d_raw["Season_Str"] = d_raw["Year"].astype(str).str.replace(r"\.0$", "", regex=True).str.strip()
    d_raw["Team_Str"] = d_raw["Team"].astype(str).str.strip()
    d_raw["Player_Str"] = d_raw["Player"].astype(str).str.strip()
    d_raw["Player_Norm"] = d_raw["Player_Str"].map(_norm_p)
    d_raw["Round_Num"] = pd.to_numeric(d_raw["Round"], errors="coerce").fillna(99).astype(int)
    d_raw["Pick_Num"] = pd.to_numeric(d_raw["Overall Pick"], errors="coerce").fillna(999).astype(int)

    dropped_or_traded = set()
    for tx_fn in ["espn_transactions_2018.xlsx", "espn_transactions_2019_2026.xlsx"]:
        if os.path.exists(tx_fn):
            try:
                tx = pd.read_excel(tx_fn)
                if not tx.empty and "Season" in tx.columns and "Player" in tx.columns:
                    tx["S_Str"] = tx["Season"].astype(str).str.replace(r"\.0$", "", regex=True).str.strip()
                    tx["P_Norm"] = tx["Player"].astype(str).map(_norm_p)
                    act_col = tx["Action"].astype(str).str.upper() if "Action" in tx.columns else pd.Series("", index=tx.index)
                    from_col = tx["From_Team"].astype(str).str.strip() if "From_Team" in tx.columns else (tx["Team"].astype(str).str.strip() if "Team" in tx.columns else pd.Series("", index=tx.index))
                    for s_v, f_v, p_v, a_v in zip(tx["S_Str"], from_col, tx["P_Norm"], act_col):
                        if a_v in ("DROP", "TRADED", "TRADE") or (f_v and f_v != "Free Agency / Waivers" and a_v != "ADD"):
                            dropped_or_traded.add((s_v, f_v, p_v))
            except Exception:
                pass

    b = _box_df.copy()
    slot_c = "Slot" if "Slot" in b.columns else ("Lineup_Slot" if "Lineup_Slot" in b.columns else "Position")
    name_c = "Player_Name" if "Player_Name" in b.columns else "Player"
    pts_c = "Actual_Points" if "Actual_Points" in b.columns else "Points"

    b["Season_Str"] = b["Season"].astype(str).str.replace(r"\.0$", "", regex=True).str.strip()
    b["Week_Num"] = pd.to_numeric(b["Week"], errors="coerce").fillna(0).astype(int)
    b["Team_Str"] = b["Team_Name"].astype(str).str.strip()
    b["Player_Norm"] = b[name_c].astype(str).map(_norm_p)
    b["Slot_Clean"] = b[slot_c].astype(str).str.strip().str.upper()
    b["Pts_Num"] = pd.to_numeric(b[pts_c], errors="coerce").fillna(0.0)
    b["Is_Bench"] = b["Slot_Clean"].isin(["BE", "IR", "BENCH", "RES"])

    team_max_wk = b.groupby(["Season_Str", "Team_Str"])["Week_Num"].max().to_dict()
    team_tot_wks = b.groupby(["Season_Str", "Team_Str"])["Week_Num"].nunique().to_dict()
    p_szn_teams = b.groupby(["Season_Str", "Player_Norm"])["Team_Str"].unique().to_dict()

    grp_stats = b.groupby(["Season_Str", "Team_Str", "Player_Norm"]).agg(
        Weeks_Rostered=("Week_Num", "nunique"),
        Max_Wk=("Week_Num", "max"),
        Min_Wk=("Week_Num", "min"),
        Starts=("Is_Bench", lambda s: int((~s).sum())),
        Bench_Pts=("Pts_Num", "sum")
    ).to_dict("index")
    del b
    gc.collect()

    out_rows = []
    for _, dr in d_raw.iterrows():
        s_str = dr["Season_Str"]
        if not include_active and s_str == "2026":
            continue
        tm_str = dr["Team_Str"]
        p_norm = dr["Player_Norm"]
        p_disp = dr["Player_Str"]
        pos_disp = str(dr.get("Position", "")).strip()

        if (s_str, tm_str, p_norm) in dropped_or_traded:
            continue

        st_info = grp_stats.get((s_str, tm_str, p_norm))
        if not st_info or st_info["Starts"] > 0:
            continue

        other_tms = [t for t in p_szn_teams.get((s_str, p_norm), []) if t != tm_str]
        if other_tms:
            continue

        tm_last_wk = team_max_wk.get((s_str, tm_str), 14)
        tm_n_wks = team_tot_wks.get((s_str, tm_str), 14)
        if st_info["Max_Wk"] < tm_last_wk or st_info["Weeks_Rostered"] < max(1, tm_n_wks - 1):
            continue

        out_rows.append({
            "Season": s_str,
            "Team": tm_str,
            "Player": p_disp,
            "Pos": pos_disp,
            "Draft Capital": f"Rd {dr['Round_Num']}, Pick {dr['Pick_Num']}",
            "Weeks Held (Bench/IR)": st_info["Weeks_Rostered"],
            "Starts": 0,
            "Bench Points": f"{st_info['Bench_Pts']:.1f}",
            "Bench_Pts_Num": float(st_info["Bench_Pts"]),
            "Round_Num": dr["Round_Num"],
            "Pick_Num": dr["Pick_Num"]
        })

    if not out_rows:
        return pd.DataFrame()
    return pd.DataFrame(out_rows).sort_values(["Round_Num", "Pick_Num", "Season"], ascending=[True, True, False]).reset_index(drop=True)

@st.cache_data(show_spinner=False)
def load_zero_starters_meta(_mtime=0.0):
    import json
    if os.path.exists("zero_starters_meta.json"):
        try:
            with open("zero_starters_meta.json", "r", encoding="utf-8") as _zf:
                return json.load(_zf)
        except Exception:
            return {}
    return {}

@st.cache_data(show_spinner=False)
def get_starter_performances(_box_df, _games, _rows_len=0):
    if _box_df.empty or _games.empty: return pd.DataFrame()
    b_c = _box_df.copy()
    b_c['Season_Str'] = b_c['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    b_c['Week_Num'] = pd.to_numeric(b_c['Week'], errors='coerce').fillna(0).astype(int)
    b_c['Team_Str'] = b_c['Team_Name'].astype(str).str.strip()
    slot_col = 'Slot' if 'Slot' in b_c.columns else ('Lineup_Slot' if 'Lineup_Slot' in b_c.columns else 'Position')
    name_col = 'Player_Name' if 'Player_Name' in b_c.columns else 'Player'
    pts_col = 'Actual_Points' if 'Actual_Points' in b_c.columns else 'Points'
    pos_col = 'Position' if 'Position' in b_c.columns else ('Pos' if 'Pos' in b_c.columns else slot_col)

    nfl_c = next((c for c in ['Pro_Team', 'NFL_Team', 'ProTeam', 'NFL', 'Team_Abbrev', 'Team_Abbr', 'Pro_Team_Abbrev', 'Pro Team', 'NFL Team'] if c in b_c.columns), None)
    b_c['NFL Team'] = b_c[nfl_c].fillna('').astype(str).str.strip() if nfl_c else ""

    starters = b_c[~b_c[slot_col].astype(str).str.strip().str.upper().isin(['BE', 'IR', 'BENCH'])].copy()
    del b_c
    starters['Points_Num'] = pd.to_numeric(starters[pts_col], errors='coerce').fillna(0)

    def clean_p(v):
        p = str(v).strip().upper()
        if p in ['K', 'PK']: return 'K'
        if p in ['D/ST', 'DST', 'DEF', 'DP']: return 'D/ST'
        return p if p in ['QB', 'RB', 'WR', 'TE'] else p
    starters['Pos'] = starters[pos_col].apply(clean_p)

    cols_to_drop = [c for c in ['Opponent_Team_Name', 'Opponent', 'Outcome'] if c in starters.columns]
    if cols_to_drop:
        starters = starters.drop(columns=cols_to_drop)

    el_g = _games[_games['Game_Type'].isin([1, 2, 4]) & (_games['Team_Name'].str.upper() != 'CAM')].copy()
    el_g['Season_Str'] = el_g['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    el_g['Week_Num'] = pd.to_numeric(el_g['Week'], errors='coerce').fillna(0).astype(int)
    el_g['Team_Str'] = el_g['Team_Name'].astype(str).str.strip()
    el_g['Outcome'] = el_g.apply(
        lambda r: f"BYE ({float(r['Actual_Points']):.1f})" if r['Game_Type'] == 4 else f"{'W' if r['W']==1 else ('L' if r['L']==1 else 'T')} ({float(r['Actual_Points']):.1f} - {float(r['Opp_Points']):.1f})",
        axis=1
    )

    el_g_sub = el_g[['Season_Str', 'Week_Num', 'Team_Str', 'Opponent_Team_Name', 'Outcome']].drop_duplicates(subset=['Season_Str', 'Week_Num', 'Team_Str'])
    merged = pd.merge(starters, el_g_sub, on=['Season_Str', 'Week_Num', 'Team_Str'], how='inner')
    del starters, el_g, el_g_sub
    gc.collect()

    opp_col = next((c for c in ['Opponent_Team_Name', 'Opponent_Team_Name_y', 'Opponent_Team_Name_x', 'Opponent'] if c in merged.columns), None)
    out_col = next((c for c in ['Outcome', 'Outcome_y', 'Outcome_x'] if c in merged.columns), None)

    merged['Player'] = merged[name_col]
    merged['Season'] = merged['Season_Str']
    merged['Week'] = merged['Week_Num']
    merged['Team'] = merged['Team_Str']
    merged['Opponent'] = merged[opp_col] if opp_col else ""
    merged['Outcome'] = merged[out_col] if out_col else ""
    return merged

def get_unique_starters_records(box_df, games, completed_only=False, completed_playoff_seasons=None):
    if box_df.empty or games.empty: return pd.DataFrame(), ""
    b_c = box_df.copy()
    b_c['Season_Str'] = b_c['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    b_c['Week_Num'] = pd.to_numeric(b_c['Week'], errors='coerce').fillna(0).astype(int)
    b_c['Team_Str'] = b_c['Team_Name'].astype(str).str.strip()
    slot_col = 'Slot' if 'Slot' in b_c.columns else ('Lineup_Slot' if 'Lineup_Slot' in b_c.columns else 'Position')
    name_col = 'Player_Name' if 'Player_Name' in b_c.columns else 'Player'
    pos_col = 'Position' if 'Position' in b_c.columns else ('Pos' if 'Pos' in b_c.columns else slot_col)

    def clean_p(v):
        p = str(v).strip().upper()
        if p in ['K', 'PK']: return 'K'
        if p in ['D/ST', 'DST', 'DEF', 'DP']: return 'D/ST'
        return p if p in ['QB', 'RB', 'WR', 'TE'] else p
    b_c['Clean_Pos'] = b_c[pos_col].apply(clean_p)
    starters = b_c[~b_c[slot_col].astype(str).str.strip().str.upper().isin(['BE', 'IR', 'BENCH'])].copy()

    reg_g = games[games['Game_Type'] == 1].copy()
    reg_g['Season_Str'] = reg_g['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    reg_g['Week_Num'] = pd.to_numeric(reg_g['Week'], errors='coerce').fillna(0).astype(int)
    reg_g['Team_Str'] = reg_g['Team_Name'].astype(str).str.strip()
    if completed_only and completed_playoff_seasons:
        reg_g = reg_g[reg_g['Season_Str'].isin(completed_playoff_seasons)]
    return pd.merge(starters, reg_g[['Season_Str', 'Week_Num', 'Team_Str']].drop_duplicates(), on=['Season_Str', 'Week_Num', 'Team_Str'], how='inner'), name_col

def get_all_streaks_records(games):
    g = games[games['Game_Type'].isin([1, 2])].copy()
    g['Season_Str'] = g['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    g['Week_Num'] = pd.to_numeric(g['Week'], errors='coerce').fillna(0).astype(int)
    g = g.sort_values(['Team_Name', 'Season_Num', 'Week_Num'])
    win_streaks, loss_streaks = [], []
    for (tm, szn), grp in g.groupby(['Team_Name', 'Season_Str']):
        curr_w, curr_l, w_start, l_start, prev_w = 0, 0, None, None, None
        for _, r in grp.iterrows():
            wk, res = r['Week'], ('W' if r['W']==1 else ('L' if r['L']==1 else 'T'))
            if res == 'W':
                if curr_w == 0: w_start = wk
                curr_w += 1
                if curr_l > 0:
                    loss_streaks.append({'Team': tm, 'Season': szn, 'Length': curr_l, 'Span': f"Week {l_start} to Week {prev_w}" if l_start != prev_w else f"Week {l_start}"})
                    curr_l, l_start = 0, None
            elif res == 'L':
                if curr_l == 0: l_start = wk
                curr_l += 1
                if curr_w > 0:
                    win_streaks.append({'Team': tm, 'Season': szn, 'Length': curr_w, 'Span': f"Week {w_start} to Week {prev_w}" if w_start != prev_w else f"Week {w_start}"})
                    curr_w, w_start = 0, None
            else:
                if curr_w > 0:
                    win_streaks.append({'Team': tm, 'Season': szn, 'Length': curr_w, 'Span': f"Week {w_start} to Week {prev_w}" if w_start != prev_w else f"Week {w_start}"})
                    curr_w, w_start = 0, None
                if curr_l > 0:
                    loss_streaks.append({'Team': tm, 'Season': szn, 'Length': curr_l, 'Span': f"Week {l_start} to Week {prev_w}" if l_start != prev_w else f"Week {l_start}"})
                    curr_l, l_start = 0, None
            prev_w = wk
        if curr_w > 0: win_streaks.append({'Team': tm, 'Season': szn, 'Length': curr_w, 'Span': f"Week {w_start} to Week {prev_w}" if w_start != prev_w else f"Week {w_start}"})
        if curr_l > 0: loss_streaks.append({'Team': tm, 'Season': szn, 'Length': curr_l, 'Span': f"Week {l_start} to Week {prev_w}" if l_start != prev_w else f"Week {l_start}"})
    return pd.DataFrame(win_streaks), pd.DataFrame(loss_streaks)

def get_monday_comebacks(box_df, games):
    if box_df.empty or games.empty: return pd.DataFrame()
    b_c = box_df.copy()
    b_c['Season_Str'] = b_c['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    b_c['Week_Num'] = pd.to_numeric(b_c['Week'], errors='coerce').fillna(0).astype(int)
    b_c['Team_Str'] = b_c['Team_Name'].astype(str).str.strip()
    slot_col = 'Slot' if 'Slot' in b_c.columns else ('Lineup_Slot' if 'Lineup_Slot' in b_c.columns else 'Position')
    name_col = 'Player_Name' if 'Player_Name' in b_c.columns else 'Player'
    pts_col = 'Actual_Points' if 'Actual_Points' in b_c.columns else 'Points'
    nfl_c = next((c for c in ['Pro_Team', 'NFL_Team', 'ProTeam', 'NFL', 'Team_Abbrev', 'Team_Abbr', 'Pro_Team_Abbrev', 'Pro Team', 'NFL Team'] if c in b_c.columns), None)
    b_c['NFL_Team_Clean'] = b_c[nfl_c].fillna('').astype(str).str.strip().str.upper() if nfl_c else ""

    date_col = next((c for c in b_c.columns if str(c).lower().strip() in ['game_date', 'date', 'weekday', 'day']), None)
    mon_lookup = load_nfl_monday_teams()
    def is_mon(r):
        if date_col and pd.notnull(r[date_col]):
            val = str(r[date_col]).strip()
            if any(m in val.lower() for m in ['mon', 'monday']): return True
            try: return pd.to_datetime(val).weekday() == 0
            except: pass
        return (r['Season_Str'], r['Week_Num'], r['NFL_Team_Clean']) in mon_lookup

    starters = b_c[~b_c[slot_col].astype(str).str.strip().str.upper().isin(['BE', 'IR', 'BENCH'])].copy()
    starters['Points_Num'] = pd.to_numeric(starters[pts_col], errors='coerce').fillna(0)
    starters['Is_Monday'] = starters.apply(is_mon, axis=1)

    matches = games[games['Game_Type'].isin([1, 2]) & (games['W'] == 1)].copy()
    matches['Season_Str'] = matches['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    matches['Week_Num'] = pd.to_numeric(matches['Week'], errors='coerce').fillna(0).astype(int)

    cbs = []
    for _, m in matches.iterrows():
        s, w, win_tm, los_tm = m['Season_Str'], m['Week_Num'], str(m['Team_Name']).strip(), str(m['Opponent_Team_Name']).strip()
        w_rst = starters[(starters['Season_Str'] == s) & (starters['Week_Num'] == w) & (starters['Team_Str'] == win_tm)]
        l_rst = starters[(starters['Season_Str'] == s) & (starters['Week_Num'] == w) & (starters['Team_Str'] == los_tm)]
        if w_rst.empty or l_rst.empty: continue
        w_mon = w_rst[w_rst['Is_Monday']]
        l_mon = l_rst[l_rst['Is_Monday']]
        if w_mon.empty: continue

        w_sun = w_rst[~w_rst['Is_Monday']]['Points_Num'].sum()
        l_sun = l_rst[~l_rst['Is_Monday']]['Points_Num'].sum()
        if l_sun > w_sun:
            def str_pl(df_sub):
                if df_sub.empty: return "-"
                return ", ".join([f"{r[name_col]} ({float(r['Points_Num']):.1f})" for _, r in df_sub.sort_values('Points_Num', ascending=False).iterrows()])
            cbs.append({
                'Deficit_Num': l_sun - w_sun,
                'Deficit Overcome': f"{l_sun - w_sun:.1f}",
                'Final Score': f"{float(m['Actual_Points']):.1f} - {float(m['Opp_Points']):.1f}",
                'Winner': win_tm, 'Loser': los_tm, 'Season': s, 'Week': w,
                'Winning Team Monday Players': str_pl(w_mon),
                'Losing Team Monday Players': str_pl(l_mon)
            })
    if cbs:
        res = pd.DataFrame(cbs).sort_values('Deficit_Num', ascending=False).head(15).reset_index(drop=True)
        res['Rank'] = res.index + 1
        return res[['Rank', 'Deficit Overcome', 'Final Score', 'Winner', 'Loser', 'Season', 'Week', 'Winning Team Monday Players', 'Losing Team Monday Players']]
    return pd.DataFrame()

def get_division_groups(szn_str, games_df):
    s_clean = str(szn_str).replace('.0', '').strip()
    if s_clean == '2017':
        return [
            ("Non-Cortland", ["Cav", "Jack", "Eli", "David", "Cam"]),
            ("Cortland", ["Max", "Austin", "Sean", "Keith", "Matt"])
        ]
    elif s_clean in ['2018', '2019']:
        g18 = games_df[(games_df['Season'] == '2018') & (games_df['Game_Type'] == 1)].groupby('Team_Name')['W'].sum().to_dict()
        g19 = games_df[(games_df['Season'] == '2019') & (games_df['Game_Type'] == 1)].groupby('Team_Name')['W'].sum().to_dict()
        mas_teams = {"Jack", "Keith", "Austin", "Noah"}
        non_mas_teams = {"Cav", "Matt", "Sean"}
        all_tms = sorted(games_df[games_df['Season'].isin(['2018', '2019'])]['Team_Name'].dropna().unique().tolist())
        for tm_cand in all_tms:
            if tm_cand in mas_teams or tm_cand in non_mas_teams:
                continue
            w18, w19 = g18.get(tm_cand, -1), g19.get(tm_cand, -1)
            if w19 in (10, 6, 5) or w18 == 3:
                mas_teams.add(tm_cand)
            elif w19 == 7 or (w18 == 9 and w19 == 9):
                non_mas_teams.add(tm_cand)
        for tm_cand in all_tms:
            if tm_cand not in mas_teams and tm_cand not in non_mas_teams:
                if len(mas_teams) < 6:
                    mas_teams.add(tm_cand)
                else:
                    non_mas_teams.add(tm_cand)
        return [
            ("M.A.S.", sorted(list(mas_teams))),
            ("Non-M.A.S.", sorted(list(non_mas_teams)))
        ]
    return []

def get_div_and_overall_finish_map(games_df, rs_ranks_df):
    out_map = {}
    rs_lookup = {}
    if rs_ranks_df is not None and not rs_ranks_df.empty and 'Team_Name' in rs_ranks_df.columns:
        for _, r in rs_ranks_df.iterrows():
            rs_lookup[(str(r['Season']).replace('.0', '').strip(), str(r['Team_Name']).strip())] = format_ordinal(r['RS_Rank'])
    reg_all = games_df[games_df['Game_Type'] == 1].copy()
    reg_all['Season_Str'] = reg_all['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    for szn_s, s_grp in reg_all.groupby('Season_Str'):
        st_s = s_grp.groupby('Team_Name').agg(W=('W', 'sum'), L=('L', 'sum'), T=('T', 'sum'), PF=('Actual_Points', 'sum')).reset_index()
        st_s['GP'] = st_s['W'] + st_s['L'] + st_s['T']
        st_s['WP'] = (st_s['W'] / st_s['GP']).fillna(0)
        st_s = st_s.sort_values(['WP', 'PF'], ascending=[False, False]).reset_index(drop=True)
        st_s['Ov_Rank'] = (st_s.index + 1).map(format_ordinal)
        ov_dict = dict(zip(st_s['Team_Name'], st_s['Ov_Rank']))

        if szn_s in ['2017', '2018', '2019']:
            div_groups = get_division_groups(szn_s, games_df)
            for div_name, members in div_groups:
                sub_d = st_s[st_s['Team_Name'].isin(members)].sort_values(['WP', 'PF'], ascending=[False, False]).reset_index(drop=True)
                for idx_d, r_d in sub_d.iterrows():
                    tm_n = r_d['Team_Name']
                    div_ord = format_ordinal(idx_d + 1)
                    ov_ord = rs_lookup.get((szn_s, tm_n)) or ov_dict.get(tm_n, "")
                    out_map[(szn_s, tm_n)] = f"{ov_ord} ({div_ord} in {div_name})"
        else:
            for tm_n, ov_ord in ov_dict.items():
                out_map[(szn_s, tm_n)] = rs_lookup.get((szn_s, tm_n)) or ov_ord
    return out_map


@st.cache_data(show_spinner=False)
def get_kicker_margin_and_onesie_records(_box_df, _games, _rows_len=0):
    if _box_df.empty or _games.empty:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    b = _box_df.copy()
    slot_c = 'Slot' if 'Slot' in b.columns else ('Lineup_Slot' if 'Lineup_Slot' in b.columns else 'Position')
    name_c = 'Player_Name' if 'Player_Name' in b.columns else 'Player'
    pts_c = 'Actual_Points' if 'Actual_Points' in b.columns else 'Points'
    pos_c = 'Position' if 'Position' in b.columns else ('Pos' if 'Pos' in b.columns else slot_c)

    b['Season_Str'] = b['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    b['Week_Num'] = pd.to_numeric(b['Week'], errors='coerce').fillna(0).astype(int)
    b['Team_Str'] = b['Team_Name'].astype(str).str.strip()
    b['Pts_Num'] = pd.to_numeric(b[pts_c], errors='coerce').fillna(0.0)
    b['Slot_Up'] = b[slot_c].astype(str).str.strip().str.upper()

    def _clean_true_pos(r):
        p = str(r[pos_c]).strip().upper()
        s = str(r['Slot_Up']).strip().upper()
        if p in ['K', 'PK'] or s in ['K', 'PK']:
            return 'K'
        if p in ['D/ST', 'DST', 'DEF', 'DP'] or s in ['D/ST', 'DST', 'DEF']:
            return 'D/ST'
        if p in ['QB', 'RB', 'WR', 'TE']:
            return p
        if s in ['QB', 'RB', 'WR', 'TE']:
            return s
        return p

    b['True_Pos'] = b.apply(_clean_true_pos, axis=1)
    is_bench = b['Slot_Up'].isin(['BE', 'IR', 'BENCH', 'RES'])
    starters = b[~is_bench].copy()
    bench = b[is_bench].copy()

    # Build lookup of starters by (Season_Str, Week_Num, Team_Str)
    start_grp = {k: grp for k, grp in starters.groupby(['Season_Str', 'Week_Num', 'Team_Str'])}
    bench_grp = {k: grp for k, grp in bench.groupby(['Season_Str', 'Week_Num', 'Team_Str'])}

    # Unique competitive games (Game_Type 1 & 2, W == 1 to inspect each matchup once)
    comp_wins = _games[_games['Game_Type'].isin([1, 2]) & (_games['W'] == 1) & (_games['Team_Name'].str.upper() != 'CAM') & (_games['Opponent_Team_Name'].str.upper() != 'CAM')].copy()
    comp_wins['Season_Str'] = comp_wins['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    comp_wins['Week_Num'] = pd.to_numeric(comp_wins['Week'], errors='coerce').fillna(0).astype(int)

    neg_heartbreaks = []
    bench_regrets = []
    kicker_flips = []
    onesie_diffs = []

    for _, m in comp_wins.iterrows():
        s = m['Season_Str']
        w = int(m['Week_Num'])
        win_tm = str(m['Team_Name']).strip()
        los_tm = str(m['Opponent_Team_Name']).strip()
        win_pts = float(m['Actual_Points'])
        los_pts = float(m['Opp_Points'])
        margin = round(win_pts - los_pts, 2)
        if margin <= 0:
            continue

        w_st = start_grp.get((s, w, win_tm), pd.DataFrame())
        l_st = start_grp.get((s, w, los_tm), pd.DataFrame())
        l_be = bench_grp.get((s, w, los_tm), pd.DataFrame())

        # 1. Negative Starter Heartbreaks (on losing team)
        if not l_st.empty:
            neg_pl = l_st[l_st['Pts_Num'] < 0.0].sort_values('Pts_Num', ascending=True)
            if not neg_pl.empty:
                worst_r = neg_pl.iloc[0]
                neg_val = float(worst_r['Pts_Num'])
                tot_neg = float(neg_pl['Pts_Num'].sum())
                # Check if benching the single worst negative starter (or all negative starters) flips/ties
                if abs(neg_val) >= margin:
                    new_los_pts = los_pts - neg_val
                    neg_heartbreaks.append({
                        'Season': s,
                        'Week': w,
                        'Loser': los_tm,
                        'Winner': win_tm,
                        'Actual Score': f"{los_pts:.1f} - {win_pts:.1f}",
                        'Loss Margin': f"{margin:.2f}",
                        'Margin_Num': margin,
                        'Negative Starter': f"{worst_r[name_c]} ({ worst_r['True_Pos'] })",
                        'Starter_Pts_Num': neg_val,
                        'Starter Pts': f"{neg_val:.1f}",
                        'Score w/ Empty Slot (0.0)': f"{new_los_pts:.1f} - {win_pts:.1f}"
                    })

        # 2. Managerial Regret (Bench Heartbreaks on losing team)
        if not l_st.empty and not l_be.empty:
            best_gain = 0.0
            best_swap_info = None
            for _, br in l_be.iterrows():
                b_pos = str(br['True_Pos'])
                b_pts = float(br['Pts_Num'])
                if b_pts <= 0:
                    continue
                # Eligible starter slots this bench player could legally replace
                if b_pos == 'QB':
                    elig_st = l_st[l_st['True_Pos'] == 'QB']
                elif b_pos in ('RB', 'WR', 'TE'):
                    elig_st = l_st[(l_st['True_Pos'] == b_pos) | (l_st['Slot_Up'].isin(['RB/WR/TE', 'FLEX']))]
                elif b_pos == 'D/ST':
                    elig_st = l_st[l_st['True_Pos'] == 'D/ST']
                elif b_pos == 'K':
                    elig_st = l_st[l_st['True_Pos'] == 'K']
                else:
                    elig_st = pd.DataFrame()

                if not elig_st.empty:
                    worst_st = elig_st.sort_values('Pts_Num', ascending=True).iloc[0]
                    st_pts = float(worst_st['Pts_Num'])
                    gain = round(b_pts - st_pts, 2)
                    if gain > margin and gain > best_gain:
                        best_gain = gain
                        best_swap_info = (worst_st, br, gain)

            if best_swap_info is not None:
                st_r, be_r, gain_v = best_swap_info
                bench_regrets.append({
                    'Season': s,
                    'Week': w,
                    'Loser': los_tm,
                    'Winner': win_tm,
                    'Actual Score': f"{los_pts:.1f} - {win_pts:.1f}",
                    'Loss Margin': f"{margin:.1f}",
                    'Margin_Num': margin,
                    'Started': f"{st_r[name_c]} ({st_r['Slot_Up']}, {float(st_r['Pts_Num']):.1f})",
                    'On Bench': f"{be_r[name_c]} ({be_r['True_Pos']}, {float(be_r['Pts_Num']):.1f})",
                    'Points Left on Bench': f"+{gain_v:.1f}",
                    'Gain_Num': gain_v,
                    'Hypothetical Score': f"{los_pts + gain_v:.1f} - {win_pts:.1f}"
                })

        # 3. Kicker Margin Games & 4. Onesie Positional Discrepancies (QB, D/ST, K)
        if not w_st.empty and not l_st.empty:
            w_k_df = w_st[w_st['True_Pos'] == 'K']
            l_k_df = l_st[l_st['True_Pos'] == 'K']
            w_k_pts = float(w_k_df['Pts_Num'].sum()) if not w_k_df.empty else 0.0
            l_k_pts = float(l_k_df['Pts_Num'].sum()) if not l_k_df.empty else 0.0
            w_no_k = round(win_pts - w_k_pts, 2)
            l_no_k = round(los_pts - l_k_pts, 2)
            if l_no_k > w_no_k:
                w_k_name = f"{w_k_df.iloc[0][name_c]} ({w_k_pts:.1f})" if not w_k_df.empty else f"None (0.0)"
                l_k_name = f"{l_k_df.iloc[0][name_c]} ({l_k_pts:.1f})" if not l_k_df.empty else f"None (0.0)"
                k_diff = round(w_k_pts - l_k_pts, 2)
                kicker_flips.append({
                    'Season': s,
                    'Week': w,
                    'Actual Winner': win_tm,
                    'Actual Loser': los_tm,
                    'Actual Score': f"{win_pts:.1f} - {los_pts:.1f}",
                    'Actual Margin': f"{margin:.1f}",
                    'Winner Kicker': w_k_name,
                    'Loser Kicker': l_k_name,
                    'Kicker Diff': f"+{k_diff:.1f}",
                    'K_Diff_Num': k_diff,
                    'No-Kicker Score': f"{l_no_k:.1f} - {w_no_k:.1f} ({los_tm} +{l_no_k - w_no_k:.1f})"
                })

            for onesie_pos in ['QB', 'D/ST', 'K']:
                w_p = w_st[w_st['True_Pos'] == onesie_pos]
                l_p = l_st[l_st['True_Pos'] == onesie_pos]
                if w_p.empty and l_p.empty:
                    continue
                wp_pts = float(w_p['Pts_Num'].sum()) if not w_p.empty else 0.0
                lp_pts = float(l_p['Pts_Num'].sum()) if not l_p.empty else 0.0
                wp_nm = ", ".join([f"{r[name_c]} ({float(r['Pts_Num']):.1f})" for _, r in w_p.iterrows()]) or "Empty (0.0)"
                lp_nm = ", ".join([f"{r[name_c]} ({float(r['Pts_Num']):.1f})" for _, r in l_p.iterrows()]) or "Empty (0.0)"
                diff_v = round(abs(wp_pts - lp_pts), 2)
                if diff_v == 0:
                    continue
                if wp_pts >= lp_pts:
                    hi_tm, hi_pl, hi_val = win_tm, wp_nm, wp_pts
                    lo_tm, lo_pl, lo_val = los_tm, lp_nm, lp_pts
                    hi_won = "Won Matchup"
                else:
                    hi_tm, hi_pl, hi_val = los_tm, lp_nm, lp_pts
                    lo_tm, lo_pl, lo_val = win_tm, wp_nm, wp_pts
                    hi_won = "Lost Matchup"
                onesie_diffs.append({
                    'Pos': onesie_pos,
                    'Diff_Num': diff_v,
                    'Positional Margin': f"+{diff_v:.1f}",
                    'Season': s,
                    'Week': w,
                    'Advantage Team': hi_tm,
                    'Advantage Player': hi_pl,
                    'Disadvantage Team': lo_tm,
                    'Disadvantage Player': lo_pl,
                    'Matchup Outcome': f"{hi_won} ({win_tm} {win_pts:.1f} - {los_tm} {los_pts:.1f})"
                })

    df_neg = pd.DataFrame(neg_heartbreaks).sort_values(['Margin_Num', 'Starter_Pts_Num'], ascending=[True, True]).reset_index(drop=True) if neg_heartbreaks else pd.DataFrame()
    df_reg = pd.DataFrame(bench_regrets).sort_values(['Margin_Num', 'Gain_Num'], ascending=[True, False]).reset_index(drop=True) if bench_regrets else pd.DataFrame()
    df_kfl = pd.DataFrame(kicker_flips).sort_values(['K_Diff_Num', 'Season', 'Week'], ascending=[False, False, False]).reset_index(drop=True) if kicker_flips else pd.DataFrame()
    df_one = pd.DataFrame(onesie_diffs).sort_values(['Diff_Num', 'Season', 'Week'], ascending=[False, False, False]).reset_index(drop=True) if onesie_diffs else pd.DataFrame()
    return df_neg, df_reg, df_kfl, df_one

def render_franchise_starter_breakdown(d_team, box_df, games, seasons_list):
    if box_df.empty:
        st.warning("Player data not found.")
        return
    c1, c2 = st.columns([1.5, 2])
    d_year = c1.selectbox("Season", ["All-Time"] + seasons_list, key="fran_dps_year")
    d_pos = c2.selectbox("Position View", ["All Positions", "QB", "RB", "WR", "TE", "K", "D/ST"], key="fran_dps_pos")
    col_dyn = "Years" if d_year == "All-Time" else "Weeks"

    b_clean = box_df.copy()
    b_clean['Season_Str'] = b_clean['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    b_clean['Week_Num'] = pd.to_numeric(b_clean['Week'], errors='coerce').fillna(0).astype(int)
    b_clean['Team_Str'] = b_clean['Team_Name'].astype(str).str.strip()

    el_g = games[(games['Team_Name'] == d_team) & (games['Game_Type'].isin([1, 2, 4]))][['Season', 'Week', 'Team_Name']].drop_duplicates()
    el_g['Season_Str'] = el_g['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
    el_g['Week_Num'] = pd.to_numeric(el_g['Week'], errors='coerce').fillna(0).astype(int)
    el_g['Team_Str'] = el_g['Team_Name'].astype(str).str.strip()

    slot_c = 'Slot' if 'Slot' in b_clean.columns else ('Lineup_Slot' if 'Lineup_Slot' in b_clean.columns else 'Position')
    name_c = 'Player_Name' if 'Player_Name' in b_clean.columns else 'Player'
    pts_c = 'Actual_Points' if 'Actual_Points' in b_clean.columns else 'Points'
    pos_c = 'Position' if 'Position' in b_clean.columns else ('Pos' if 'Pos' in b_clean.columns else slot_c)
    nfl_c = next((c for c in ['Pro_Team', 'NFL_Team', 'ProTeam', 'NFL', 'Team_Abbrev', 'Team_Abbr', 'Pro_Team_Abbrev', 'Pro Team', 'NFL Team'] if c in b_clean.columns), None)
    b_clean['NFL_Team_Clean'] = b_clean[nfl_c].fillna('').astype(str).str.strip() if nfl_c else ""

    starters = b_clean[(b_clean['Team_Str'] == d_team) & (~b_clean[slot_c].astype(str).str.strip().str.upper().isin(['BE', 'IR', 'BENCH']))]
    counted = pd.merge(starters, el_g[['Season_Str', 'Week_Num', 'Team_Str']], on=['Season_Str', 'Week_Num', 'Team_Str'], how='inner')
    if d_year != "All-Time":
        counted = counted[counted['Season_Str'] == str(d_year)]

    def clean_p(v):
        p = str(v).strip().upper()
        if p in ['K', 'PK']: return 'K'
        if p in ['D/ST', 'DST', 'DEF', 'DP']: return 'D/ST'
        return p if p in ['QB', 'RB', 'WR', 'TE'] else p
    counted['Clean_Pos'] = counted[pos_c].apply(clean_p)
    counted[pts_c] = pd.to_numeric(counted[pts_c], errors='coerce').fillna(0)

    def s_sum(grp, col):
        if col and col in grp.columns:
            return int(round(pd.to_numeric(grp[col], errors='coerce').fillna(0).sum()))
        return 0

    def build_table(p_target):
        sub = counted[counted['Clean_Pos'] == p_target]
        if sub.empty: return pd.DataFrame()
        rows = []
        for player, grp in sub.groupby(name_c):
            pts = pd.to_numeric(grp[pts_c], errors='coerce').fillna(0).sum()
            if pts <= 0: continue
            starts = len(grp)
            tms = ", ".join(sorted(set(t for t in grp['NFL_Team_Clean'] if t))) or "-"
            t_str = ", ".join(sorted(set(grp['Season_Str']), key=lambda x: int(x) if x.isdigit() else 0)) if d_year == "All-Time" else format_ranges(grp['Week_Num'].dropna().tolist())
            row = {'Player': player, 'NFL Team': tms, 'Starts': starts, 'Points_Num': pts, 'Points': f"{pts:.1f}", 'PPG': f"{pts/starts:.1f}", col_dyn: t_str}
            if p_target == 'QB': row.update({'Pass Yds': s_sum(grp, 'Passing_Yards'), 'Pass TD': s_sum(grp, 'Passing_TDs'), 'INT': s_sum(grp, 'Passing_Interceptions'), 'Rush Yds': s_sum(grp, 'Rushing_Yards'), 'Rush TD': s_sum(grp, 'Rushing_TDs')})
            elif p_target == 'RB': row.update({'Rush Yds': s_sum(grp, 'Rushing_Yards'), 'Rush TD': s_sum(grp, 'Rushing_TDs'), 'Rec': s_sum(grp, 'Receptions'), 'Rec Yds': s_sum(grp, 'Receiving_Yards'), 'Rec TD': s_sum(grp, 'Receiving_TDs')})
            elif p_target in ['WR', 'TE']:
                row.update({'Rec': s_sum(grp, 'Receptions'), 'Rec Yds': s_sum(grp, 'Receiving_Yards'), 'Rec TD': s_sum(grp, 'Receiving_TDs')})
                if p_target == 'WR': row.update({'Rush Yds': s_sum(grp, 'Rushing_Yards'), 'Rush TD': s_sum(grp, 'Rushing_TDs')})
            elif p_target == 'K': row.update({'FGM': s_sum(grp, 'FGM'), 'XPM': s_sum(grp, 'XPM')})
            elif p_target == 'D/ST': row.update({'Sacks': s_sum(grp, 'Sacks'), 'INT': s_sum(grp, 'Def_INT'), 'FR': s_sum(grp, 'Fumbles_Recovered'), 'TD': s_sum(grp, 'Def_TD')})
            rows.append(row)
        if not rows: return pd.DataFrame()
        df = pd.DataFrame(rows).sort_values(['Points_Num', 'Starts'], ascending=[False, False]).reset_index(drop=True)
        base = ['Player', 'NFL Team', 'Starts'] if p_target != 'D/ST' else ['Player', 'Starts']
        stats_cols = {
            'QB': ['Pass Yds', 'Pass TD', 'INT', 'Rush Yds', 'Rush TD'],
            'RB': ['Rush Yds', 'Rush TD', 'Rec', 'Rec Yds', 'Rec TD'],
            'WR': ['Rec', 'Rec Yds', 'Rec TD', 'Rush Yds', 'Rush TD'],
            'TE': ['Rec', 'Rec Yds', 'Rec TD'],
            'K': ['FGM', 'XPM'],
            'D/ST': ['Sacks', 'INT', 'FR', 'TD']
        }.get(p_target, [])
        return df[[c for c in base + stats_cols + ['Points', 'PPG', col_dyn] if c in df.columns]]

    # Consolidated Positional Summary (strictly by true player position, ignoring Flex slot labels)
    st.write(f"### Consolidated Positional Scoring Summary ({d_year})")
    st.caption("Grouped strictly by each player's true position (`QB`, `RB`, `WR`, `TE`, `D/ST`, `K`) regardless of whether they were started in a standard or Flex (`RB/WR/TE`) slot.")
    pos_order_all = ['QB', 'RB', 'WR', 'TE', 'D/ST', 'K']
    tot_team_pts = float(counted[pts_c].sum()) if not counted.empty else 0.0
    cons_rows = []
    for p_code in pos_order_all:
        sub_p = counted[counted['Clean_Pos'] == p_code]
        if sub_p.empty:
            continue
        p_starts = len(sub_p)
        p_pts = float(sub_p[pts_c].sum())
        p_uniq = sub_p[name_c].nunique()
        p_lead = sub_p.groupby(name_c)[pts_c].sum().sort_values(ascending=False)
        top_p_str = f"{p_lead.index[0]} ({p_lead.iloc[0]:,.1f})" if not p_lead.empty else "-"
        cons_rows.append({
            'Position': p_code,
            'Starts': p_starts,
            'Unique Starters': p_uniq,
            'Total Points': f"{p_pts:,.1f}",
            'Pts / Start': f"{p_pts / p_starts:.1f}" if p_starts > 0 else "0.0",
            '% of Team Scoring': f"{(p_pts / tot_team_pts * 100.0):.1f}%" if tot_team_pts > 0 else "0.0%",
            'Top Contributor': top_p_str
        })
    if cons_rows:
        render_html_table(pd.DataFrame(cons_rows), left_align_cols=['Top Contributor'])
    st.divider()

    pos_list = ['QB', 'RB', 'WR', 'TE', 'K', 'D/ST'] if d_pos == "All Positions" else [d_pos]
    titles = {'QB': 'Quarterbacks (QB)', 'RB': 'Running Backs (RB)', 'WR': 'Wide Receivers (WR)', 'TE': 'Tight Ends (TE)', 'K': 'Kickers (K)', 'D/ST': 'Defense / Special Teams (D/ST)'}
    for p_code in pos_list:
        st.write(f"### {titles[p_code]}")
        tbl = build_table(p_code)
        if not tbl.empty: render_html_table(tbl)
        else: st.info(f"No {titles[p_code]} on record.")
        if p_code == 'D/ST' and d_year == "All-Time":
            unstarted = get_unstarted_defenses(counted[counted['Clean_Pos'] == 'D/ST'], name_c)
            if unstarted:
                st.markdown(f"<div style='margin-top: 10px; font-size: 14px;'><b>Defenses Never Started ({len(unstarted)}):</b> {', '.join(unstarted)}</div>", unsafe_allow_html=True)
            else:
                st.markdown("<div style='margin-top: 10px; font-size: 14px;'><b>Defenses Never Started:</b> None (All 32 NFL team defenses have been started)</div>", unsafe_allow_html=True)

    st.divider()
    st.write(f"### NFL Franchise Production Breakdown ({d_year})")
    def map_row_to_nfl_team(r):
        abbr = str(r.get('NFL_Team_Clean', '')).strip().upper()
        if abbr in NFL_ABBR_TO_FULL: return NFL_ABBR_TO_FULL[abbr]
        p_name = str(r.get(name_c, '')).upper()
        for full_name, nicks, abbrs in NFL_32_DEFENSES:
            if abbr in abbrs or any(nick in p_name for nick in nicks): return full_name
        return None
    counted_nfl = counted.copy()
    counted_nfl['Mapped_NFL_Team'] = counted_nfl.apply(map_row_to_nfl_team, axis=1)
    nfl_summary_rows = []
    for nfl_team in ALL_32_NFL_TEAMS:
        t_data = counted_nfl[counted_nfl['Mapped_NFL_Team'] == nfl_team]
        starts_cnt = len(t_data)
        tot_pts = t_data[pts_c].sum()
        pts_per_start = tot_pts / starts_cnt if starts_cnt > 0 else 0.0
        pos_pts = t_data.groupby('Clean_Pos')[pts_c].sum().to_dict() if not t_data.empty else {}
        if not t_data.empty and tot_pts > 0:
            p_lead = t_data.groupby(name_c)[pts_c].sum().sort_values(ascending=False)
            top_player_str = f"{p_lead.index[0]} ({p_lead.iloc[0]:.1f})"
        else: top_player_str = "-"
        nfl_summary_rows.append({
            'NFL Team': nfl_team, 'Starts': starts_cnt, 'Points_Num': tot_pts, 'Points': f"{tot_pts:.1f}",
            'Pts / Start': f"{pts_per_start:.1f}", 'QB': f"{pos_pts.get('QB', 0.0):.1f}", 'RB': f"{pos_pts.get('RB', 0.0):.1f}",
            'WR': f"{pos_pts.get('WR', 0.0):.1f}", 'TE': f"{pos_pts.get('TE', 0.0):.1f}", 'K': f"{pos_pts.get('K', 0.0):.1f}",
            'D/ST': f"{pos_pts.get('D/ST', 0.0):.1f}", 'Top Contributor': top_player_str
        })
    df_nfl = pd.DataFrame(nfl_summary_rows).sort_values(['Points_Num', 'Starts', 'NFL Team'], ascending=[False, False, True]).reset_index(drop=True)
    df_nfl = apply_competition_rank(df_nfl, 'Points_Num', round_digits=1)
    render_html_table(df_nfl[['Rank', 'NFL Team', 'Starts', 'Points', 'Pts / Start', 'QB', 'RB', 'WR', 'TE', 'K', 'D/ST', 'Top Contributor']], left_align_cols=['NFL Team', 'Top Contributor'])

def render_player_records_section(box_df_in=None, preselected_rec=None):
    b_use = box_df_in if (box_df_in is not None and not box_df_in.empty) else box_df
    rec_options = [
        "Single-Game Player Records",
        "QB + Pass Catcher Stacks",
        "Single-Team Lineup Highs",
        "Situational Lineup Records",
        "Roster & Starter Milestones"
    ]
    if preselected_rec is None or preselected_rec not in rec_options:
        rec_type = st.radio(
            "Select Category:",
            rec_options,
            horizontal=True,
            key="players_tab_rec_sub"
        )
        st.write("---")
    else:
        rec_type = preselected_rec

    rs_map = {(str(r['Season']).replace('.0','').strip(), str(r['Team_Name']).strip()): format_ordinal(r['RS_Rank']) for _, r in rs_ranks_df.iterrows()} if not rs_ranks_df.empty and 'Team_Name' in rs_ranks_df.columns else {}
    po_all = games[games['Game_Type'] == 2]
    po_map = {(str(s).replace('.0','').strip(), str(t).strip()): get_playoff_outcome(grp) for (s, t), grp in po_all.groupby(['Season', 'Team_Name'])} if not po_all.empty else {}

    def _is_win_loss(outcome_val):
        s_out = str(outcome_val).strip().upper()
        if s_out.startswith("W"): return "W"
        if s_out.startswith("L"): return "L"
        if s_out.startswith("T"): return "T"
        return ""

    if rec_type == "Single-Game Player Records":
        sg_mode = st.radio(
            "View:",
            ["Highest Scoring Starters", "Lowest Scoring Starters", "Negative Starters (Non-D/ST)"],
            horizontal=True,
            key="sg_player_rec_mode"
        )
        p = get_starter_performances(b_use, games, len(b_use))
        if not p.empty:
            if sg_mode == "Highest Scoring Starters":
                top = p.sort_values(['Points_Num', 'Season', 'Week'], ascending=[False, False, False]).head(20).reset_index(drop=True)
                top = apply_competition_rank(top, 'Points_Num', round_digits=1)
                top['Points'] = top.apply(lambda r: make_box_link(f"{float(r['Points_Num']):.1f}", r['Season'], r['Week'], r['Team']), axis=1)
                render_html_table(top[['Rank', 'Player', 'Pos', 'NFL Team', 'Points', 'Season', 'Week', 'Team', 'Opponent', 'Outcome']])
            elif sg_mode == "Lowest Scoring Starters":
                low = p.sort_values(['Points_Num', 'Season', 'Week'], ascending=[True, False, False]).head(20).reset_index(drop=True)
                low = apply_competition_rank(low, 'Points_Num', round_digits=1)
                low['Points'] = low.apply(lambda r: make_box_link(f"{float(r['Points_Num']):.1f}", r['Season'], r['Week'], r['Team']), axis=1)
                render_html_table(low[['Rank', 'Player', 'Pos', 'NFL Team', 'Points', 'Season', 'Week', 'Team', 'Opponent', 'Outcome']])
            else:
                neg = p[(~p['Pos'].isin(['D/ST', 'DST', 'DEF', 'DP'])) & (p['Points_Num'] < 0)].sort_values(['Points_Num', 'Season', 'Week'], ascending=[True, False, False]).reset_index(drop=True)
                if not neg.empty:
                    neg = apply_competition_rank(neg, 'Points_Num', round_digits=1)
                    neg['Points'] = neg.apply(lambda r: make_box_link(f"{float(r['Points_Num']):.1f}", r['Season'], r['Week'], r['Team']), axis=1)
                    render_html_table(neg[['Rank', 'Player', 'Pos', 'NFL Team', 'Points', 'Season', 'Week', 'Team', 'Opponent', 'Outcome']])

    elif rec_type == "QB + Pass Catcher Stacks":
        stk_view = st.radio(
            "Stack View:",
            ["Highest Single-Game Stacks", "Career Total Stacks", "Lowest Single-Game Stacks (< 10 Pts)"],
            horizontal=True,
            key="stk_sub_view"
        )
        p = get_starter_performances(b_use, games, len(b_use))
        if not p.empty:
            p_valid_nfl = p[~p['NFL Team'].astype(str).str.strip().isin(['', '-', 'FA', 'NONE', 'NAN'])].copy()
            p_valid_nfl['NFL_Clean'] = p_valid_nfl['NFL Team'].astype(str).str.strip()
            qbs_df = p_valid_nfl[p_valid_nfl['Pos'] == 'QB']
            cat_df = p_valid_nfl[p_valid_nfl['Pos'].isin(['WR', 'TE'])]
            merged_stks = pd.merge(
                qbs_df[['Season', 'Week', 'Team', 'NFL_Clean', 'Player', 'Points_Num', 'Opponent', 'Outcome']],
                cat_df[['Season', 'Week', 'Team', 'NFL_Clean', 'Player', 'Pos', 'Points_Num']],
                on=['Season', 'Week', 'Team', 'NFL_Clean'],
                suffixes=('_QB', '_Cat')
            )
            if not merged_stks.empty:
                merged_stks['Combined_Num'] = merged_stks['Points_Num_QB'].astype(float) + merged_stks['Points_Num_Cat'].astype(float)

            if stk_view == "Highest Single-Game Stacks":
                stks = []
                if not merged_stks.empty:
                    top_m = merged_stks.sort_values(['Combined_Num', 'Season', 'Week'], ascending=[False, False, False]).head(25)
                    for _, mr in top_m.iterrows():
                        s, w, tm, comb = mr['Season'], mr['Week'], mr['Team'], float(mr['Combined_Num'])
                        stks.append({
                            'QB': f"{mr['Player_QB']} ({float(mr['Points_Num_QB']):.1f})",
                            'Pass Catcher': f"{mr['Player_Cat']} ({float(mr['Points_Num_Cat']):.1f})",
                            'Pos': mr['Pos'], 'NFL Team': mr['NFL_Clean'], 'Combined_Num': comb,
                            'Combined Pts': make_box_link(f"{comb:.1f}", s, w, tm),
                            'Season': s, 'Week': w, 'Team': tm, 'Opponent': mr['Opponent'], 'Outcome': mr['Outcome']
                        })
                if stks:
                    res = pd.DataFrame(stks).sort_values(['Combined_Num', 'Season', 'Week'], ascending=[False, False, False]).head(25).reset_index(drop=True)
                    res = apply_competition_rank(res, 'Combined_Num', round_digits=1)
                    render_html_table(res[['Rank', 'QB', 'Pass Catcher', 'Pos', 'NFL Team', 'Combined Pts', 'Season', 'Week', 'Team', 'Opponent', 'Outcome']])

            elif stk_view == "Career Total Stacks":
                stk_mode = st.radio("Grouping:", ["By Manager + Duo", "All-Time Duo (All Managers)"], horizontal=True, key="career_stk_mode")
                raw_pairs = []
                for (s, w, tm), g_df in p.groupby(['Season', 'Week', 'Team']):
                    qbs, catchers = g_df[g_df['Pos'] == 'QB'], g_df[g_df['Pos'].isin(['WR', 'TE'])]
                    for _, qr in qbs.iterrows():
                        nfl = str(qr['NFL Team']).strip()
                        if nfl and nfl not in ['-', 'FA', 'NONE', 'NAN']:
                            for _, cr in catchers[catchers['NFL Team'].astype(str).str.strip() == nfl].iterrows():
                                q_pts = float(qr['Points_Num'])
                                c_pts = float(cr['Points_Num'])
                                wl = _is_win_loss(qr['Outcome'])
                                raw_pairs.append({
                                    'Manager': str(tm).strip(),
                                    'QB': str(qr['Player']).strip(),
                                    'Catcher': str(cr['Player']).strip(),
                                    'Pos': str(cr['Pos']).strip(),
                                    'NFL': nfl,
                                    'Season': str(s).strip(),
                                    'Week': int(w),
                                    'QB_Pts': q_pts,
                                    'Catcher_Pts': c_pts,
                                    'Comb_Pts': q_pts + c_pts,
                                    'W': 1 if wl == 'W' else 0,
                                    'L': 1 if wl == 'L' else 0,
                                    'T': 1 if wl == 'T' else 0
                                })
                if raw_pairs:
                    rp_df = pd.DataFrame(raw_pairs)
                    grp_cols = ['Manager', 'QB', 'Catcher', 'Pos'] if stk_mode.startswith("By Manager") else ['QB', 'Catcher', 'Pos']
                    career_rows = []
                    for keys, grp in rp_df.groupby(grp_cols):
                        starts = len(grp)
                        tot_comb = grp['Comb_Pts'].sum()
                        tot_q = grp['QB_Pts'].sum()
                        tot_c = grp['Catcher_Pts'].sum()
                        best_row = grp.sort_values('Comb_Pts', ascending=False).iloc[0]
                        w_c, l_c, t_c = int(grp['W'].sum()), int(grp['L'].sum()), int(grp['T'].sum())
                        rec_str = f"{w_c}-{l_c}" + (f"-{t_c}" if t_c > 0 else "")
                        nfl_list = ", ".join(sorted(set(grp['NFL'])))
                        szn_list = ", ".join(sorted(set(grp['Season'])))
                        row_d = {
                            'QB': grp['QB'].iloc[0],
                            'Pass Catcher': grp['Catcher'].iloc[0],
                            'Pos': grp['Pos'].iloc[0],
                            'NFL Team': nfl_list,
                            'Starts': starts,
                            'Record': rec_str,
                            'Combined_Num': tot_comb,
                            'Combined Pts': f"{tot_comb:,.1f}",
                            'QB Pts': f"{tot_q:,.1f}",
                            'Rec Pts': f"{tot_c:,.1f}",
                            'Avg / Gm': f"{tot_comb / starts:.1f}",
                            'Best Game': make_box_link(f"{best_row['Comb_Pts']:.1f} ({best_row['Season']} W{best_row['Week']})", best_row['Season'], best_row['Week'], best_row['Manager']),
                            'Seasons': szn_list
                        }
                        if stk_mode.startswith("By Manager"):
                            row_d['Team'] = grp['Manager'].iloc[0]
                        else:
                            row_d['Managers'] = ", ".join(sorted(set(grp['Manager'])))
                        career_rows.append(row_d)
                    c_df = pd.DataFrame(career_rows).sort_values(['Combined_Num', 'Starts'], ascending=[False, False]).head(25).reset_index(drop=True)
                    c_df = apply_competition_rank(c_df, 'Combined_Num', round_digits=1)
                    if stk_mode.startswith("By Manager"):
                        cols_show = ['Rank', 'Team', 'QB', 'Pass Catcher', 'Pos', 'NFL Team', 'Starts', 'Record', 'Combined Pts', 'QB Pts', 'Rec Pts', 'Avg / Gm', 'Best Game', 'Seasons']
                    else:
                        cols_show = ['Rank', 'QB', 'Pass Catcher', 'Pos', 'NFL Team', 'Starts', 'Record', 'Combined Pts', 'QB Pts', 'Rec Pts', 'Avg / Gm', 'Best Game', 'Managers']
                    render_html_table(c_df[cols_show], left_align_cols=['Seasons', 'Managers'])

            else:
                low_stks = []
                for (s, w, tm), g_df in p.groupby(['Season', 'Week', 'Team']):
                    qbs, catchers = g_df[g_df['Pos'] == 'QB'], g_df[g_df['Pos'].isin(['WR', 'TE'])]
                    for _, qr in qbs.iterrows():
                        nfl = str(qr['NFL Team']).strip()
                        if nfl and nfl not in ['-', 'FA', 'NONE', 'NAN']:
                            for _, cr in catchers[catchers['NFL Team'].astype(str).str.strip() == nfl].iterrows():
                                comb = float(qr['Points_Num']) + float(cr['Points_Num'])
                                if comb < 10.0:
                                    wl = _is_win_loss(qr['Outcome'])
                                    low_stks.append({
                                        'QB': f"{qr['Player']} ({float(qr['Points_Num']):.1f})",
                                        'Pass Catcher': f"{cr['Player']} ({float(cr['Points_Num']):.1f})",
                                        'Pos': cr['Pos'], 'NFL Team': nfl, 'Combined_Num': comb,
                                        'Combined Pts': make_box_link(f"{comb:.1f}", s, w, tm),
                                        'Season': s, 'Week': w, 'Team': tm, 'Opponent': qr['Opponent'],
                                        'Outcome': qr['Outcome'], 'WL': wl
                                    })
                if low_stks:
                    ls_df = pd.DataFrame(low_stks).sort_values(['Combined_Num', 'Season', 'Week'], ascending=[True, False, False]).reset_index(drop=True)
                    ls_df = apply_competition_rank(ls_df, 'Combined_Num', round_digits=1)
                    w_tot = sum(1 for x in low_stks if x['WL'] == 'W')
                    l_tot = sum(1 for x in low_stks if x['WL'] == 'L')
                    st.markdown(f"**League-Wide Record with a Sub-10 Point Stack:** **`{w_tot}-{l_tot}`** ({w_tot / max(1, w_tot+l_tot)*100:.1f}%)")
                    render_html_table(ls_df[['Rank', 'QB', 'Pass Catcher', 'Pos', 'NFL Team', 'Combined Pts', 'Season', 'Week', 'Team', 'Opponent', 'Outcome']])
                else:
                    st.info("No starting stacks under 10.0 combined points found.")

    elif rec_type == "Single-Team Lineup Highs":
        p = get_starter_performances(b_use, games, len(b_use))
        if not p.empty:
            min_p = st.radio("Minimum Starters from Same NFL Team:", ["2+ Starters", "3+ Starters", "1+ Starters (Includes Solo)"], horizontal=True, key="one_nfl_min_p")
            min_cnt = 2 if min_p.startswith("2") else (3 if min_p.startswith("3") else 1)
            nfl_games = []
            for (s, w, tm, nfl), grp in p.groupby(['Season', 'Week', 'Team', 'NFL Team']):
                nfl_str = str(nfl).strip()
                if not nfl_str or nfl_str in ['-', 'FA', 'NONE', 'NAN'] or len(grp) < min_cnt:
                    continue
                tot_pts = float(grp['Points_Num'].sum())
                grp_sorted = grp.sort_values('Points_Num', ascending=False)
                breakdown = ", ".join([f"{r['Player']} ({r['Pos']}, {float(r['Points_Num']):.1f})" for _, r in grp_sorted.iterrows()])
                nfl_games.append({
                    'NFL Team': nfl_str,
                    'Starters': len(grp),
                    'Points_Num': tot_pts,
                    'Combined Pts': make_box_link(f"{tot_pts:.1f}", s, w, tm),
                    'Starters Breakdown': breakdown,
                    'Season': s, 'Week': w, 'Team': tm,
                    'Opponent': grp['Opponent'].iloc[0],
                    'Outcome': grp['Outcome'].iloc[0]
                })
            if nfl_games:
                ng_df = pd.DataFrame(nfl_games).sort_values(['Points_Num', 'Starters', 'Season'], ascending=[False, False, False]).head(25).reset_index(drop=True)
                ng_df = apply_competition_rank(ng_df, 'Points_Num', round_digits=1)
                render_html_table(ng_df[['Rank', 'NFL Team', 'Starters', 'Combined Pts', 'Starters Breakdown', 'Season', 'Week', 'Team', 'Opponent', 'Outcome']], left_align_cols=['Starters Breakdown'])

    elif rec_type == "Situational Lineup Records":
        sit_mode = st.radio(
            "Lineup Scenario:",
            [
                "40+ Point Starter in Lineup",
                "Any Negative Starter (< 0.0 Pts)",
                "Negative Non-D/ST Starter (< 0.0 Pts)",
                "Negative D/ST (< 0.0 Pts)",
                "-5.0 or Worse Starter (<= -5.0 Pts)",
                "Zero-Point Starters (0.0 Pts)"
            ],
            horizontal=True,
            key="sit_lineup_mode"
        )
        p = get_starter_performances(b_use, games, len(b_use))
        if not p.empty and sit_mode == "Zero-Point Starters (0.0 Pts)":
            z_meta = load_zero_starters_meta(os.path.getmtime("zero_starters_meta.json") if os.path.exists("zero_starters_meta.json") else 0.0)
            z_df = p[p['Points_Num'] == 0.0].copy()
            if not z_df.empty:
                z_df['Season_Clean'] = z_df['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
                z_df['Season_Num'] = pd.to_numeric(z_df['Season_Clean'], errors='coerce').fillna(0).astype(int)
                z_df['Week_Int'] = pd.to_numeric(z_df['Week'], errors='coerce').fillna(0).astype(int)

                def _classify_zero(row):
                    k = f"{row['Season_Clean']}|{int(row['Week_Int'])}|{str(row['Team']).strip()}|{str(row['Player']).strip()}"
                    info = z_meta.get(k)
                    if info:
                        return pd.Series([info.get('cat', 'Played (0.0)'), info.get('detail', '')])
                    pos_u = str(row['Pos']).upper()
                    if pos_u in ['D/ST', 'DST', 'DEF', 'DP']:
                        return pd.Series(['Played (D/ST)', 'Played (D/ST)'])
                    return pd.Series(['Unverified (0.0)', 'Pending snap lookup'])

                z_df[['Zero_Cat', 'Zero_Detail']] = z_df.apply(_classify_zero, axis=1)

                zc1, zc2 = st.columns([3, 1.4])
                with zc1:
                    z_cat_sel = st.radio(
                        "Zero-Point Category:",
                        [
                            "All Zero Starters",
                            "Avoidable (Bye + Injured/DNP)",
                            "Bye / No Game",
                            "Injured / Inactive (DNP)",
                            "Played (0.0 — Non-D/ST)",
                            "Played (D/ST)"
                        ],
                        horizontal=True,
                        key="sit_zero_cat"
                    )
                with zc2:
                    z_era_sel = st.radio(
                        "Box Score Era:",
                        ["All (2017+)", "2019+ (Official ESPN)"],
                        horizontal=True,
                        key="sit_zero_era"
                    )

                if z_era_sel == "2019+ (Official ESPN)":
                    z_df = z_df[z_df['Season_Num'] >= 2019].copy()
                else:
                    st.caption("Note: 2017–2018 lineups come from reconstructed box scores (all 15 Bye/No Game rows occur in 2017–2018). Switch to **2019+ (Official ESPN)** for official ESPN API lineups only.")

                if z_cat_sel == "Avoidable (Bye + Injured/DNP)":
                    z_filt = z_df[z_df['Zero_Cat'].isin(['Bye / No Game', 'Injured / Inactive (DNP)'])].copy()
                elif z_cat_sel == "Bye / No Game":
                    z_filt = z_df[z_df['Zero_Cat'] == 'Bye / No Game'].copy()
                elif z_cat_sel == "Injured / Inactive (DNP)":
                    z_filt = z_df[z_df['Zero_Cat'] == 'Injured / Inactive (DNP)'].copy()
                elif z_cat_sel == "Played (0.0 — Non-D/ST)":
                    z_filt = z_df[z_df['Zero_Cat'] == 'Played (0.0)'].copy()
                elif z_cat_sel == "Played (D/ST)":
                    z_filt = z_df[z_df['Zero_Cat'] == 'Played (D/ST)'].copy()
                else:
                    z_filt = z_df.copy()

                if not z_filt.empty:
                    z_game_map = {}
                    z_mgr = {}
                    for _, r in z_filt.iterrows():
                        tm_s = str(r['Team'])
                        g_key = (r['Season_Clean'], int(r['Week_Int']), tm_s)
                        wl = _is_win_loss(r['Outcome'])
                        if g_key not in z_game_map:
                            z_game_map[g_key] = {'Team': tm_s, 'WL': wl}
                        if tm_s not in z_mgr:
                            z_mgr[tm_s] = {
                                'W': 0, 'L': 0, 'T': 0, 'Starts': 0,
                                'Bye': 0, 'DNP': 0, 'Played': 0, 'DST': 0,
                                'Latest_Key': (-1, -1), 'Latest_Str': '-'
                            }
                        z_mgr[tm_s]['Starts'] += 1
                        cat_v = r['Zero_Cat']
                        if cat_v == 'Bye / No Game': z_mgr[tm_s]['Bye'] += 1
                        elif cat_v == 'Injured / Inactive (DNP)': z_mgr[tm_s]['DNP'] += 1
                        elif cat_v == 'Played (D/ST)': z_mgr[tm_s]['DST'] += 1
                        else: z_mgr[tm_s]['Played'] += 1
                        lk = (int(r['Season_Num']), int(r['Week_Int']))
                        if lk > z_mgr[tm_s]['Latest_Key']:
                            z_mgr[tm_s]['Latest_Key'] = lk
                            z_mgr[tm_s]['Latest_Str'] = make_box_link(f"{r['Player']} ({r['Season_Clean']} W{int(r['Week_Int'])})", r['Season_Clean'], int(r['Week_Int']), tm_s)

                    for g_key, g_info in z_game_map.items():
                        tm_s = g_info['Team']
                        if g_info['WL'] == 'W': z_mgr[tm_s]['W'] += 1
                        elif g_info['WL'] == 'L': z_mgr[tm_s]['L'] += 1
                        elif g_info['WL'] == 'T': z_mgr[tm_s]['T'] += 1

                    z_rows = []
                    for tm_s, d in z_mgr.items():
                        g_tot = d['W'] + d['L'] + d['T']
                        wp = (d['W'] + 0.5 * d['T']) / g_tot * 100.0 if g_tot > 0 else 0.0
                        z_rows.append({
                            'Team': tm_s,
                            'Total 0.0s': d['Starts'],
                            'Bye / No Game': d['Bye'],
                            'Injured / DNP': d['DNP'],
                            'Played (0.0)': d['Played'],
                            'Played (D/ST)': d['DST'],
                            'Games': g_tot,
                            'Record': f"{d['W']}-{d['L']}" + (f"-{d['T']}" if d['T'] > 0 else "") if g_tot > 0 else "-",
                            'Win %': f"{wp:.1f}%" if g_tot > 0 else "-",
                            'Wins_Num': d['W'],
                            'Games_Num': g_tot,
                            'Most Recent': d['Latest_Str']
                        })

                    z_tbl = pd.DataFrame(z_rows).sort_values(['Total 0.0s', 'Games_Num', 'Wins_Num'], ascending=[False, False, False]).reset_index(drop=True)
                    z_tbl = apply_competition_rank(z_tbl, 'Total 0.0s', round_digits=0)
                    tw_z = sum(x['Wins_Num'] for x in z_rows)
                    tg_z = sum(x['Games_Num'] for x in z_rows)
                    tot_starts_z = sum(x['Total 0.0s'] for x in z_rows)
                    st.markdown(f"**League-Wide ({z_cat_sel}):** **`{tot_starts_z}`** starts across **`{tg_z}`** games — Record: **`{tw_z}-{tg_z - tw_z}`** (`{tw_z/max(1,tg_z)*100:.1f}%`)")

                    if z_cat_sel == "All Zero Starters":
                        render_html_table(z_tbl[['Rank', 'Team', 'Total 0.0s', 'Bye / No Game', 'Injured / DNP', 'Played (0.0)', 'Played (D/ST)', 'Games', 'Record', 'Win %']])
                    elif z_cat_sel == "Avoidable (Bye + Injured/DNP)":
                        render_html_table(z_tbl[['Rank', 'Team', 'Total 0.0s', 'Bye / No Game', 'Injured / DNP', 'Games', 'Record', 'Win %']].rename(columns={'Total 0.0s': 'Avoidable 0.0s'}))
                    else:
                        render_html_table(z_tbl[['Rank', 'Team', 'Total 0.0s', 'Games', 'Record', 'Win %', 'Most Recent']].rename(columns={'Total 0.0s': 'Starts'}), left_align_cols=['Most Recent'])

                    st.markdown("#### Zero-Point Starter Game Log")
                    z_tm_filter = st.selectbox("Filter Log by Fantasy Team:", ["All Teams"] + sorted(z_filt['Team'].unique().tolist()), key="sit_zero_tm_filter")
                    z_log = z_filt if z_tm_filter == "All Teams" else z_filt[z_filt['Team'] == z_tm_filter]
                    z_log = z_log.sort_values(['Season_Num', 'Week_Int', 'Team', 'Player'], ascending=[False, False, True, True]).reset_index(drop=True)
                    z_log['Pts'] = z_log.apply(lambda r: make_box_link("0.0", r['Season_Clean'], int(r['Week_Int']), r['Team']), axis=1)
                    render_html_table(
                        z_log[['Season_Clean', 'Week_Int', 'Team', 'Player', 'Pos', 'NFL Team', 'Zero_Cat', 'Zero_Detail', 'Opponent', 'Outcome', 'Pts']].rename(
                            columns={'Season_Clean': 'Season', 'Week_Int': 'Week', 'NFL Team': 'NFL', 'Zero_Cat': 'Category', 'Zero_Detail': 'Details'}
                        ),
                        left_align_cols=['Player', 'Category', 'Details']
                    )
                else:
                    st.info("No matching zero-point starter games found for this filter.")
            else:
                st.info("No zero-point starter games found.")
        elif not p.empty:
            is_dst_pos = p['Pos'].isin(['D/ST', 'DST', 'DEF', 'DP'])
            if sit_mode == "40+ Point Starter in Lineup":
                sub_p = p[p['Points_Num'] >= 40.0].copy()
                is_high = True
                col_cnt_lbl = "40+ Pt Games"
                col_ext_lbl = "Best 40+ Performance"
            elif sit_mode == "Any Negative Starter (< 0.0 Pts)":
                sub_p = p[p['Points_Num'] < 0.0].copy()
                is_high = False
                col_cnt_lbl = "Games"
                col_ext_lbl = "Worst Performance"
            elif sit_mode == "Negative Non-D/ST Starter (< 0.0 Pts)":
                sub_p = p[(~is_dst_pos) & (p['Points_Num'] < 0.0)].copy()
                is_high = False
                col_cnt_lbl = "Games"
                col_ext_lbl = "Worst Performance"
            elif sit_mode == "Negative D/ST (< 0.0 Pts)":
                sub_p = p[is_dst_pos & (p['Points_Num'] < 0.0)].copy()
                is_high = False
                col_cnt_lbl = "Games"
                col_ext_lbl = "Worst D/ST Start"
            else:
                sub_p = p[p['Points_Num'] <= -5.0].copy()
                is_high = False
                col_cnt_lbl = "Games"
                col_ext_lbl = "Worst Start"

            if not sub_p.empty:
                game_map = {}
                mgr_d = {}
                for _, r in sub_p.iterrows():
                    tm_s = str(r['Team'])
                    g_key = (str(r['Season']), int(r['Week']), tm_s)
                    wl = _is_win_loss(r['Outcome'])
                    if g_key not in game_map:
                        game_map[g_key] = {'Team': tm_s, 'WL': wl}
                    if tm_s not in mgr_d:
                        mgr_d[tm_s] = {'W': 0, 'L': 0, 'T': 0, 'Instances': 0, 'Ext_Val': -999.0 if is_high else 999.0, 'Ext_Str': '-'}
                    mgr_d[tm_s]['Instances'] += 1
                    pts_v = float(r['Points_Num'])
                    if (is_high and pts_v > mgr_d[tm_s]['Ext_Val']) or (not is_high and pts_v < mgr_d[tm_s]['Ext_Val']):
                        mgr_d[tm_s]['Ext_Val'] = pts_v
                        mgr_d[tm_s]['Ext_Str'] = make_box_link(f"{r['Player']} ({pts_v:.1f}, {r['Season']} W{r['Week']})", r['Season'], r['Week'], tm_s)

                for g_key, g_info in game_map.items():
                    tm_s = g_info['Team']
                    if g_info['WL'] == 'W': mgr_d[tm_s]['W'] += 1
                    elif g_info['WL'] == 'L': mgr_d[tm_s]['L'] += 1
                    elif g_info['WL'] == 'T': mgr_d[tm_s]['T'] += 1

                s_rows = []
                for tm_s, st_d in mgr_d.items():
                    g_tot = st_d['W'] + st_d['L'] + st_d['T']
                    if g_tot == 0:
                        continue
                    wp = (st_d['W'] + 0.5 * st_d['T']) / g_tot * 100.0
                    s_rows.append({
                        'Team': tm_s,
                        col_cnt_lbl: g_tot,
                        'Record': f"{st_d['W']}-{st_d['L']}" + (f"-{st_d['T']}" if st_d['T'] > 0 else ""),
                        'Win %': f"{wp:.1f}%",
                        'Wins_Num': st_d['W'],
                        'Games_Num': g_tot,
                        col_ext_lbl: st_d['Ext_Str']
                    })
                s_df = pd.DataFrame(s_rows).sort_values(['Games_Num', 'Wins_Num'], ascending=[False, False]).reset_index(drop=True)
                s_df = apply_competition_rank(s_df, 'Games_Num', round_digits=0)
                tw = sum(x['Wins_Num'] for x in s_rows)
                tg = sum(x['Games_Num'] for x in s_rows)
                st.markdown(f"**League-Wide Record ({sit_mode}):** **`{tw}-{tg - tw}`** (`{tw/max(1,tg)*100:.1f}%`)")
                render_html_table(s_df[['Rank', 'Team', col_cnt_lbl, 'Record', 'Win %', col_ext_lbl]], left_align_cols=[col_ext_lbl])
            else:
                st.info("No matching performances found.")

    elif rec_type == "Roster & Starter Milestones":
        ms_mode = st.radio(
            "Milestone:",
            [
                "Most Unique Players Started",
                "Least Unique Players Started",
                "Most Fantasy Teams Started For",
                "Started on Same Fantasy Team for 3+ NFL Teams",
                "Drafted, Never Dropped & Never Started"
            ],
            horizontal=True,
            key="ms_sub_mode"
        )
        if ms_mode in ["Most Unique Players Started", "Least Unique Players Started"]:
            is_least = (ms_mode == "Least Unique Players Started")
            st_data, name_col = get_unique_starters_records(b_use, games, completed_only=is_least, completed_playoff_seasons=completed_playoff_seasons)
            if not st_data.empty:
                pf = st.radio("Position Filter:", ["All Positions", "QB", "RB", "WR", "TE", "K", "D/ST"], horizontal=True, key=f"pt_pos_{ms_mode}")
                sub = st_data if pf == "All Positions" else st_data[st_data['Clean_Pos'] == pf]
                rows = []
                for (s, tm), grp in sub.groupby(['Season_Str', 'Team_Str']):
                    pl = sorted(list(set(str(x).strip() for x in grp[name_col].dropna().unique() if str(x).strip())))
                    rows.append({
                        'Season': s, 'Team': tm, 'Players Started': len(pl),
                        'Regular Season Finish': rs_map.get((s, tm), ""),
                        'Playoff Outcome': po_map.get((s, tm), ""), 'Player List': ", ".join(pl)
                    })
                if rows:
                    df = pd.DataFrame(rows).sort_values(['Players Started', 'Season'], ascending=[is_least, False]).head(15).reset_index(drop=True)
                    df = apply_competition_rank(df, 'Players Started', round_digits=0)
                    render_html_table(df[['Rank', 'Season', 'Team', 'Players Started', 'Regular Season Finish', 'Playoff Outcome', 'Player List']], left_align_cols=['Player List'])
        elif ms_mode == "Most Fantasy Teams Started For":
            p = get_starter_performances(b_use, games, len(b_use))
            if not p.empty:
                trav = [{'Player': pl, 'Pos': grp['Pos'].mode().iloc[0], 'Teams Count': len(set(grp['Team'])), 'Fantasy Teams': ", ".join(sorted(set(grp['Team'])))} for pl, grp in p[~p['Pos'].isin(['D/ST', 'DST', 'DEF', 'DP'])].groupby('Player') if len(set(grp['Team'])) > 1]
                if trav:
                    df = pd.DataFrame(trav).sort_values(['Teams Count', 'Player'], ascending=[False, True]).head(15).reset_index(drop=True)
                    df = apply_competition_rank(df, 'Teams Count', round_digits=0)
                    render_html_table(df[['Rank', 'Player', 'Pos', 'Teams Count', 'Fantasy Teams']], left_align_cols=['Fantasy Teams'])
        elif ms_mode == "Started on Same Fantasy Team for 3+ NFL Teams":
            p = get_starter_performances(b_use, games, len(b_use))
            if not p.empty:
                journeys = []
                for (pl, tm), grp in p[~p['Pos'].isin(['D/ST', 'DST', 'DEF', 'DP'])].groupby(['Player', 'Team']):
                    nfls = sorted(set(t for t in grp['NFL Team'] if t and t not in ['-', 'FA', 'NONE']))
                    if len(nfls) >= 3:
                        journeys.append({'Player': pl, 'Pos': grp['Pos'].mode().iloc[0], 'Fantasy Team': tm, 'NFL Teams Count': len(nfls), 'NFL Teams': ", ".join(nfls)})
                if journeys:
                    df = pd.DataFrame(journeys).sort_values(['NFL Teams Count', 'Player'], ascending=[False, True]).reset_index(drop=True)
                    df = apply_competition_rank(df, 'NFL Teams Count', round_digits=0)
                    render_html_table(df[['Rank', 'Player', 'Pos', 'Fantasy Team', 'NFL Teams Count', 'NFL Teams']], left_align_cols=['NFL Teams'])
        elif ms_mode == "Drafted, Never Dropped & Never Started":
            inc_26 = st.checkbox("Include active 2026 season (through current week)", value=True, key="bw_inc_2026")
            bw_df = get_drafted_never_dropped_never_started(box_df, games, include_active=inc_26)
            if not bw_df.empty:
                st.caption("Players drafted by a manager, held on that same roster for the entire season without ever being dropped or traded, and never placed in the starting lineup (`0` starts).")
                bw_df = apply_competition_rank(bw_df, 'Pick_Num', round_digits=0)
                bw_df['Regular Season Finish'] = bw_df.apply(lambda r: rs_map.get((str(r['Season']).strip(), str(r['Team']).strip()), ""), axis=1)
                bw_df['Playoff Outcome'] = bw_df.apply(lambda r: po_map.get((str(r['Season']).strip(), str(r['Team']).strip()), ""), axis=1)
                render_html_table(bw_df[['Rank', 'Season', 'Team', 'Player', 'Pos', 'Draft Capital', 'Weeks Held (Bench/IR)', 'Bench Points', 'Regular Season Finish', 'Playoff Outcome']])
            else:
                st.info("No players found matching Drafted, Never Dropped & Never Started.")

# ================= GLOBAL DATA INITIALIZATION =================
st.title("DFFL Reference")

games = load_data(_file_mtime("FantasyOddsModel2026-v1_2.xlsb"), _file_mtime("live_override.csv"), _file_mtime("espn_fantasy_complete_stats_2017_2026.xlsx"))
box_df = load_box_scores(_file_mtime("espn_fantasy_complete_stats_2017_2026.xlsx"), _file_mtime("cloud_cache_Box_Scores.pkl"))
game_top_map = get_game_top_scorers(box_df, len(box_df))

teams = sorted(games['Team_Name'].dropna().unique().tolist())
teams_no_cam = sorted([t for t in teams if str(t).strip().upper() != 'CAM'])
seasons_list = sorted(
    games['Season'].dropna().unique().tolist(),
    key=lambda x: int(x) if str(x).isdigit() else 0,
    reverse=True
)
completed_playoff_seasons = set(
    games[games['Game_Type'] == 2]['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip().unique()
)
rs_ranks_df = load_rs_rankings("FantasyOddsModel2026-v1_2.xlsb", teams, games)

# ================= DEEP-LINK BOX SCORE ROUTER =================
from urllib.parse import quote

def make_box_link(label, szn, wk, tm):
    s_clean = str(szn).replace('.0', '').strip()
    w_clean = int(float(wk))
    t_clean = quote(str(tm).strip())
    return f'<a href="?box_szn={s_clean}&box_wk={w_clean}&box_tm={t_clean}" target="_self" style="color: #2563eb; text-decoration: underline; font-weight: inherit;">{label}</a>'

def make_matchup_link(label, tm_a, tm_b):
    a_c = quote(str(tm_a).strip())
    b_c = quote(str(tm_b).strip())
    return f'<a href="?matchup_a={a_c}&matchup_b={b_c}" target="_self" style="color: #2563eb; text-decoration: underline; font-weight: 600;">{label}</a>'

_qp = st.query_params
if "matchup_a" in _qp and "matchup_b" in _qp:
    _ma = str(_qp["matchup_a"]).strip()
    _mb = str(_qp["matchup_b"]).strip()
    if _ma in teams:
        st.session_state["m_team_a"] = _ma
    if _mb in teams and _mb != _ma:
        st.session_state["m_team_b"] = _mb
    st.session_state["main_nav_tab"] = "Matchups"
    st.query_params.clear()
    st.rerun()

if "box_szn" in _qp and "box_wk" in _qp and "box_tm" in _qp:
    _target_szn = str(_qp["box_szn"]).strip()
    try:
        _target_wk = int(float(_qp["box_wk"]))
    except Exception:
        _target_wk = 1
    _target_tm = str(_qp["box_tm"]).strip()
    if _target_szn in seasons_list:
        st.session_state["b_szn"] = _target_szn
    st.session_state["b_wk"] = _target_wk
    st.session_state["b_tm"] = _target_tm
    st.session_state["main_nav_tab"] = "Box Scores"
    st.query_params.clear()
    st.rerun()

# ================= TAB DECLARATIONS =================
NAV_TABS = [
    "Home", "Standings", "Playoffs", "Box Scores", "Schedule", "Matchups",
    "Franchise", "Records", "Draft", "Transactions", "Players", "Deadball Era"
]
if "main_nav_tab" not in st.session_state or st.session_state["main_nav_tab"] not in NAV_TABS:
    st.session_state["main_nav_tab"] = "Home"

st.markdown('''<style>
div[role="radiogroup"] {
    gap: 6px;
    border-bottom: 2px solid #e2e8f0;
    padding-bottom: 8px;
    margin-bottom: 12px;
}
</style>''', unsafe_allow_html=True)

# Deep-link routing via URL query params (?tab=Playoffs&view=Playoff+Machine&live=1)
_qp_tab_raw = str(_qp.get("tab", "") or "").strip()
_qp_view_raw = str(_qp.get("view", "") or "").strip()
_qp_live_raw = str(_qp.get("live", "") or "").strip().lower()
_qp_sig = (_qp_tab_raw.lower(), _qp_view_raw.lower(), _qp_live_raw)

if not st.session_state.get("_qp_initialized"):
    st.session_state["_qp_initialized"] = True
    if any(_qp_sig):
        _nav_lookup = {t.lower(): t for t in NAV_TABS}
        _t_low = _qp_tab_raw.lower().replace("-", " ").replace("_", " ").strip()
        if _t_low in ("playoff machine", "machine", "pm"):
            st.session_state["main_nav_tab"] = "Playoffs"
            st.session_state["po_tab_view_mode"] = "Playoff Machine"
        elif _t_low in _nav_lookup:
            st.session_state["main_nav_tab"] = _nav_lookup[_t_low]

        if _qp_view_raw:
            _v_low = _qp_view_raw.lower().replace("-", " ").replace("_", " ").strip()
            _po_view_aliases = {
                "playoff machine": "Playoff Machine",
                "machine": "Playoff Machine",
                "pm": "Playoff Machine",
                "playoff brackets": "Playoff Brackets",
                "brackets": "Playoff Brackets",
                "championships": "Championships",
                "finals": "Championships",
                "champs": "Championships",
                "all time playoff record by team": "All-Time Playoff Record by Team",
                "playoff record": "All-Time Playoff Record by Team",
                "records": "All-Time Playoff Record by Team",
            }
            if _v_low in _po_view_aliases:
                st.session_state["po_tab_view_mode"] = _po_view_aliases[_v_low]

        if _qp_live_raw in ("1", "true", "yes", "on"):
            st.session_state["pm_live_enabled"] = True
active_tab = st.radio("Navigation", NAV_TABS, horizontal=True, label_visibility="collapsed", key="main_nav_tab")

# Keep browser URL synced to current tab so any page can be copy-pasted directly
if st.query_params.get("tab") != active_tab:
    st.query_params["tab"] = active_tab
if active_tab != "Playoffs":
    for _k_rm in ("view", "live"):
        if _k_rm in st.query_params:
            del st.query_params[_k_rm]

# ================= TAB 0: HOME =================
LPG_SERIES_CONFIG = {
    "2026": {
        "weeks": [15, 16, 17],
        "team_a": "Max",
        "team_b": "Eli",
        "seed_a": 11,
        "seed_b": 12,
        "weekly_adj_a": 0.0,
        "weekly_adj_b": -20.0,
        "adj_label": "Eli receives ?20.0 pts/wk (?60.0 total over Weeks 15?17)",
    },
}

def _render_lpg_tracker(games_df, szn_clean, box_link_fn=None, max_width="780px", title_prefix="###"):
    cfg = LPG_SERIES_CONFIG.get(str(szn_clean))
    if not cfg:
        return False
    lpg_df = games_df[
        (games_df["Season"].astype(str).str.replace(r"\.0$", "", regex=True).str.strip() == str(szn_clean))
        & (games_df["Game_Type"] == 5)
    ].copy()
    if lpg_df.empty:
        return False

    ta, tb = cfg["team_a"], cfg["team_b"]
    sa, sb = cfg["seed_a"], cfg["seed_b"]
    adj_a, adj_b = float(cfg["weekly_adj_a"]), float(cfg["weekly_adj_b"])
    weeks = cfg["weeks"]

    lpg_df["Week_Int"] = pd.to_numeric(lpg_df["Week_Num"], errors="coerce").fillna(0).astype(int)
    raw_by_wk = {}
    for _, r in lpg_df.iterrows():
        wk_i = int(r["Week_Int"])
        tm = str(r["Team_Name"]).strip()
        raw_by_wk[(wk_i, tm)] = float(r["Actual_Points"])

    run_a = run_b = raw_sum_a = raw_sum_b = 0.0
    adj_applied_a = adj_applied_b = 0.0
    played_wks = []
    tr_html = []

    for wk_i in weeks:
        has_wk = (wk_i, ta) in raw_by_wk and (wk_i, tb) in raw_by_wk
        if has_wk:
            played_wks.append(wk_i)
            ra, rb = raw_by_wk[(wk_i, ta)], raw_by_wk[(wk_i, tb)]
            na, nb = ra + adj_a, rb + adj_b
            raw_sum_a += ra; raw_sum_b += rb
            adj_applied_a += adj_a; adj_applied_b += adj_b
            run_a += na; run_b += nb

            ra_disp = box_link_fn(f"{ra:.2f}", szn_clean, wk_i, ta) if box_link_fn else f"{ra:.2f}"
            rb_disp = box_link_fn(f"{rb:.2f}", szn_clean, wk_i, tb) if box_link_fn else f"{rb:.2f}"
            a_adj_s = f"{adj_a:+.1f}" if adj_a else "0.0"
            b_adj_s = f"{adj_b:+.1f}" if adj_b else "0.0"
            diff_wk = na - nb
            if abs(diff_wk) < 0.005:
                wk_lead = "Tied"
            elif diff_wk > 0:
                wk_lead = f"{ta} +{diff_wk:.2f}"
            else:
                wk_lead = f"{tb} +{abs(diff_wk):.2f}"
            tr_html.append(
                f'<tr>'
                f'<td style="padding:6px 8px;font-weight:700;border-bottom:1px solid #e5e7eb;">Wk {wk_i}</td>'
                f'<td style="padding:6px 8px;text-align:right;border-bottom:1px solid #e5e7eb;">{ra_disp}</td>'
                f'<td style="padding:6px 8px;text-align:right;color:#64748b;border-bottom:1px solid #e5e7eb;">{a_adj_s}</td>'
                f'<td style="padding:6px 8px;text-align:right;font-weight:700;border-bottom:1px solid #e5e7eb;">{na:.2f}</td>'
                f'<td style="padding:6px 8px;text-align:right;border-bottom:1px solid #e5e7eb;">{rb_disp}</td>'
                f'<td style="padding:6px 8px;text-align:right;color:#b91c1c;border-bottom:1px solid #e5e7eb;">{b_adj_s}</td>'
                f'<td style="padding:6px 8px;text-align:right;font-weight:700;border-bottom:1px solid #e5e7eb;">{nb:.2f}</td>'
                f'<td style="padding:6px 8px;text-align:right;font-weight:700;border-bottom:1px solid #e5e7eb;">{wk_lead}</td>'
                f'</tr>'
            )
        else:
            a_adj_s = f"{adj_a:+.1f}" if adj_a else "0.0"
            b_adj_s = f"{adj_b:+.1f}" if adj_b else "0.0"
            tr_html.append(
                f'<tr style="color:#94a3b8;background:#f8fafc;">'
                f'<td style="padding:6px 8px;border-bottom:1px solid #e5e7eb;">Wk {wk_i}</td>'
                f'<td style="padding:6px 8px;text-align:right;border-bottom:1px solid #e5e7eb;">?</td>'
                f'<td style="padding:6px 8px;text-align:right;border-bottom:1px solid #e5e7eb;">{a_adj_s}</td>'
                f'<td style="padding:6px 8px;text-align:right;border-bottom:1px solid #e5e7eb;">Pending</td>'
                f'<td style="padding:6px 8px;text-align:right;border-bottom:1px solid #e5e7eb;">?</td>'
                f'<td style="padding:6px 8px;text-align:right;border-bottom:1px solid #e5e7eb;">{b_adj_s}</td>'
                f'<td style="padding:6px 8px;text-align:right;border-bottom:1px solid #e5e7eb;">Pending</td>'
                f'<td style="padding:6px 8px;text-align:right;border-bottom:1px solid #e5e7eb;">?</td>'
                f'</tr>'
            )

    last_wk = max(played_wks) if played_wks else 0
    rem_wks = len(weeks) - len(played_wks)
    diff_tot = run_a - run_b
    if abs(diff_tot) < 0.005:
        status_txt = f"TIED ({run_a:.2f} ? {run_b:.2f})"
    elif diff_tot > 0:
        status_txt = f"{ta} leads by +{diff_tot:.2f}"
    else:
        status_txt = f"{tb} leads by +{abs(diff_tot):.2f}"
    if rem_wks == 0:
        status_txt = f"FINAL ? {ta if diff_tot >= 0 else tb} escapes last place (+{abs(diff_tot):.2f})"

    raw_diff = raw_sum_b - raw_sum_a
    raw_ldr = f"{tb} +{raw_diff:.2f}" if raw_diff > 0 else (f"{ta} +{abs(raw_diff):.2f}" if raw_diff < 0 else "Tied")
    rem_note = f" ? {rem_wks} wk(s) left ({rem_wks * adj_b:+.1f} pending for {tb})" if rem_wks > 0 and adj_b else ""
    a_bg = "#ecfdf5;border:1px solid #a7f3d0;" if diff_tot > 0 else "#f8fafc;border:1px solid #e2e8f0;"
    b_bg = "#ecfdf5;border:1px solid #a7f3d0;" if diff_tot < 0 else "#f8fafc;border:1px solid #e2e8f0;"

    st.markdown(f"{title_prefix} {szn_clean} Last Place Game Tracker (Weeks {weeks[0]}?{weeks[-1]})")
    html = "".join([
        f'<div style="max-width:{max_width};border:1px solid #e2e8f0;border-left:5px solid #dc2626;border-radius:10px;background:#ffffff;padding:14px 16px;margin:4px 0 12px 0;box-shadow:0 1px 2px rgba(0,0,0,0.04);">',
        f'<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px;">',
        f'<div style="font-size:13px;color:#475569;font-weight:600;">Through Week {last_wk} of {weeks[-1]} &bull; Highest 3-week adjusted score escapes last place</div>',
        f'<span style="background:#fef2f2;color:#991b1b;border:1px solid #fecaca;font-size:12px;font-weight:800;padding:3px 10px;border-radius:999px;">{status_txt}</span>',
        f'</div>',
        f'<div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:12px;">',
        f'<div style="background:{a_bg}border-radius:8px;padding:10px 12px;">',
        f'<div style="font-size:11px;font-weight:700;color:#64748b;text-transform:uppercase;">#{sa} {ta}</div>',
        f'<div style="font-size:26px;font-weight:900;color:#0f172a;line-height:1.15;">{run_a:.2f}</div>',
        f'<div style="font-size:11px;color:#64748b;">Raw: {raw_sum_a:.2f} &bull; Adj applied: {adj_applied_a:+.1f}</div>',
        f'</div>',
        f'<div style="background:{b_bg}border-radius:8px;padding:10px 12px;">',
        f'<div style="font-size:11px;font-weight:700;color:#64748b;text-transform:uppercase;">#{sb} {tb}</div>',
        f'<div style="font-size:26px;font-weight:900;color:#0f172a;line-height:1.15;">{run_b:.2f}</div>',
        f'<div style="font-size:11px;color:#64748b;">Raw: {raw_sum_b:.2f} &bull; Adj applied: {adj_applied_b:+.1f}</div>',
        f'</div>',
        f'</div>',
        f'<div style="overflow-x:auto;">',
        f'<table style="width:100%;border-collapse:collapse;font-size:12.5px;">',
        f'<thead><tr style="background:#f1f5f9;color:#334155;font-size:11px;text-transform:uppercase;">',
        f'<th style="padding:6px 8px;text-align:left;">Week</th>',
        f'<th style="padding:6px 8px;text-align:right;">{ta} Raw</th>',
        f'<th style="padding:6px 8px;text-align:right;">Adj</th>',
        f'<th style="padding:6px 8px;text-align:right;">{ta} Net</th>',
        f'<th style="padding:6px 8px;text-align:right;">{tb} Raw</th>',
        f'<th style="padding:6px 8px;text-align:right;">Adj</th>',
        f'<th style="padding:6px 8px;text-align:right;">{tb} Net</th>',
        f'<th style="padding:6px 8px;text-align:right;">Wk Margin</th>',
        f'</tr></thead>',
        f'<tbody>{"".join(tr_html)}',
        f'<tr style="background:#f8fafc;font-weight:800;border-top:2px solid #cbd5e1;">',
        f'<td style="padding:7px 8px;">Total</td>',
        f'<td style="padding:7px 8px;text-align:right;">{raw_sum_a:.2f}</td>',
        f'<td style="padding:7px 8px;text-align:right;color:#64748b;">{adj_applied_a:+.1f}</td>',
        f'<td style="padding:7px 8px;text-align:right;">{run_a:.2f}</td>',
        f'<td style="padding:7px 8px;text-align:right;">{raw_sum_b:.2f}</td>',
        f'<td style="padding:7px 8px;text-align:right;color:#b91c1c;">{adj_applied_b:+.1f}</td>',
        f'<td style="padding:7px 8px;text-align:right;">{run_b:.2f}</td>',
        f'<td style="padding:7px 8px;text-align:right;">{ta + " +" + f"{diff_tot:.2f}" if diff_tot > 0 else (tb + " +" + f"{abs(diff_tot):.2f}" if diff_tot < 0 else "Tied")}</td>',
        f'</tr></tbody></table></div>',
        f'<div style="font-size:11px;color:#64748b;margin-top:8px;">Raw scoring so far: <b>{raw_ldr}</b> &bull; {cfg["adj_label"]}{rem_note}. Raw scores are kept separate for Box Scores, Weekly Bags, and player stats; Last Place Game weeks are excluded from All-Time H2H records.</div>',
        f'</div>',
    ])
    st.markdown(html, unsafe_allow_html=True)
    return True

if active_tab == "Home":
    import odds_engine

    cur_szn = seasons_list[0] if seasons_list else "2026"
    szn_clean = str(cur_szn).replace('.0', '').strip()
    szn_reg = games[(games['Season'] == szn_clean) & (games['Game_Type'] == 1)].copy()

    if not szn_reg.empty:
        max_wk = int(szn_reg['Week_Num'].max())

        def _calc_home_streak(tm_df):
            if tm_df.empty:
                return ""
            ordered = tm_df.sort_values('Week_Num')
            results = ['W' if r['W'] == 1 else ('L' if r['L'] == 1 else ('T' if r['T'] == 1 else '')) for _, r in ordered.iterrows()]
            results = [r for r in results if r]
            if not results:
                return ""
            last = results[-1]
            cnt = 0
            for r in reversed(results):
                if r == last:
                    cnt += 1
                else:
                    break
            return f"{last}{cnt}"

        streaks_map = szn_reg.groupby('Team_Name').apply(_calc_home_streak).to_dict()
        stnd_h = szn_reg.groupby('Team_Name').agg(
            W=('W', 'sum'), L=('L', 'sum'), T=('T', 'sum'), PF=('Actual_Points', 'sum')
        ).reset_index()
        stnd_h['GP'] = stnd_h['W'] + stnd_h['L'] + stnd_h['T']
        stnd_h['WP'] = (stnd_h['W'] / stnd_h['GP']).fillna(0.0)
        stnd_h = stnd_h.sort_values(['WP', 'PF'], ascending=[False, False]).reset_index(drop=True)
        stnd_h['Rank'] = (stnd_h.index + 1).map(format_ordinal)
        stnd_h['Streak'] = stnd_h['Team_Name'].map(streaks_map).fillna("")

        szn_records = szn_reg[['Week_Num', 'Team_Name', 'Opponent_Team_Name', 'Actual_Points', 'Opp_Points', 'W', 'L', 'T']].to_dict('records')
        odds_df, odds_meta = odds_engine.run_playoff_odds_simulation_cached(
            szn_clean, max_wk, szn_records, div_groups=None, n_wl_scenarios=5000, n_score_passes=10
        )

        po_ml_map, bye_ml_map, lpg_ml_map = {}, {}, {}
        if not odds_df.empty:
            for _, orow in odds_df.iterrows():
                tm_k = str(orow['Team']).strip()
                po_raw = str(orow.get('Playoff ML', '')).strip()
                bye_raw = str(orow.get('Bye ML', '')).strip()
                lpg_raw = str(orow.get('Last Place Game ML', '')).strip()
                po_ml_map[tm_k] = "Clinched" if po_raw == "CLINCHED" else ("Eliminated" if po_raw == "ELIM" else po_raw)
                bye_ml_map[tm_k] = "Clinched" if bye_raw == "CLINCHED" else ("" if bye_raw in ("ELIM", "") else bye_raw)
                lpg_ml_map[tm_k] = "Clinched" if lpg_raw == "CLINCHED" else ("" if lpg_raw in ("ELIM", "") else lpg_raw)

        stnd_h['PF_Fmt'] = stnd_h['PF'].apply(lambda x: f"{float(x):.1f}")
        stnd_h['Playoff Odds'] = stnd_h['Team_Name'].map(po_ml_map).fillna("")
        stnd_h['Bye Odds'] = stnd_h['Team_Name'].map(bye_ml_map).fillna("")
        stnd_h['Last Game Odds'] = stnd_h['Team_Name'].map(lpg_ml_map).fillna("")

        home_stnd_disp = stnd_h[['Rank', 'Team_Name', 'W', 'L', 'Streak', 'PF_Fmt', 'Playoff Odds', 'Bye Odds', 'Last Game Odds']].rename(
            columns={'Team_Name': 'Team', 'PF_Fmt': 'PF'}
        )

        def _hl_home_stnd(row):
            styles = []
            po_v = str(row.get('Playoff Odds', '')).strip()
            bye_v = str(row.get('Bye Odds', '')).strip()
            lpg_v = str(row.get('Last Game Odds', '')).strip()
            for c in row.index:
                if (c == 'Playoff Odds' and po_v == 'Clinched') or (c == 'Bye Odds' and bye_v == 'Clinched'):
                    styles.append('background-color: #dcfce7; color: #166534; font-weight: 700;')
                elif c == 'Playoff Odds' and po_v == 'Eliminated':
                    styles.append('background-color: #fee2e2; color: #991b1b;')
                elif (c == 'Bye Odds' and bye_v == '') or (c == 'Last Game Odds' and lpg_v == ''):
                    styles.append('background-color: #f1f5f9; color: #94a3b8;')
                elif c in ('Playoff Odds', 'Bye Odds', 'Last Game Odds'):
                    styles.append('font-family: monospace; font-weight: 600;')
                else:
                    styles.append('')
            return styles

        st.markdown(f"### {szn_clean} Standings & Moneylines (Through Week {max_wk})")
        render_html_table(home_stnd_disp, highlight_fn=_hl_home_stnd, max_width="780px")
        _render_lpg_tracker(games, szn_clean, box_link_fn=make_box_link, max_width="780px", title_prefix="###")

        col_lw, col_nw = st.columns([1.05, 1.35])

        rec_lookup = dict(zip(stnd_h['Team_Name'], stnd_h.apply(lambda r: f"{int(r['W'])}-{int(r['L'])}" + (f"-{int(r['T'])}" if r['T'] > 0 else ""), axis=1)))

        with col_lw:
            st.markdown(f"### Week {max_wk} Scoreboard")
            lw_games = szn_reg[szn_reg['Week_Num'] == max_wk].copy()
            seen_lw = set()
            lw_rows = []
            for _, r in lw_games.iterrows():
                t1 = str(r['Team_Name']).strip()
                t2 = str(r['Opponent_Team_Name']).strip()
                pk = tuple(sorted([t1, t2]))
                if pk in seen_lw:
                    continue
                seen_lw.add(pk)
                p1 = float(r['Actual_Points'])
                p2 = float(r['Opp_Points'])
                if p2 > p1:
                    t1, t2 = t2, t1
                    p1, p2 = p2, p1
                lw_rows.append({
                    'Winner': f"{t1} ({rec_lookup.get(t1, '')})",
                    'Win Pts': make_box_link(f"{p1:.1f}", szn_clean, max_wk, t1),
                    'Loser': f"{t2} ({rec_lookup.get(t2, '')})",
                    'Loss Pts': make_box_link(f"{p2:.1f}", szn_clean, max_wk, t2),
                    'Margin': f"{abs(p1 - p2):.1f}"
                })
            if lw_rows:
                hl_lw = lambda r: ['font-weight: 700;' if c in ('Winner', 'Win Pts') else '' for c in r.index]
                render_html_table(pd.DataFrame(lw_rows), highlight_fn=hl_lw)

        with col_nw:
            next_wk_lev = odds_meta.get('next_wk_leverage', [])
            if next_wk_lev:
                n_wk_num = next_wk_lev[0]['Week']
                st.markdown(f"### Week {n_wk_num} Matchups & Playoff Leverage")

                def _ml_to_prob_fallback(ml_str):
                    s = str(ml_str).strip()
                    if s == "CLINCHED": return 1.0
                    if s == "ELIM": return 0.0
                    try:
                        v = float(s.replace("+", ""))
                        return (-v / (-v + 100.0)) if v < 0 else (100.0 / (v + 100.0))
                    except Exception:
                        return 0.0

                def _pill(text, bg, fg, extra_style=""):
                    return (
                        f'<span style="display:inline-block; min-width:112px; text-align:center; '
                        f'font-size:11px; font-weight:700; padding:1px 7px; border-radius:4px; '
                        f'background:{bg}; color:{fg}; line-height:18px; {extra_style}">{text}</span>'
                    )

                def _fmt_team_best_swing(tm_name, item, pfx):
                    win_ml = item.get(f'{pfx}_Win_ML')
                    loss_ml = item.get(f'{pfx}_Loss_ML')
                    po_sw = item.get(f'{pfx}_Swing_Pct')
                    if po_sw is None:
                        po_sw = max(0.0, (_ml_to_prob_fallback(win_ml) - _ml_to_prob_fallback(loss_ml)) * 100.0)
                    po_sw = float(po_sw or 0.0)
                    bye_sw = float(item.get(f'{pfx}_Bye_Swing_Pct', 0.0) or 0.0)
                    lp_sw = float(item.get(f'{pfx}_LP_Swing_Pct', 0.0) or 0.0)
                    bye_locked = bool(item.get(f'{pfx}_Bye_Locked', False))
                    lp_locked = bool(item.get(f'{pfx}_LP_Locked', False))

                    candidates = [(po_sw, "Playoffs"), (bye_sw, "Bye"), (lp_sw, "Last Place Game")]
                    best_val, best_lbl = max(candidates, key=lambda x: x[0])
                    pill_colors = {
                        "Playoffs": ("#dbeafe", "#1e40af"),
                        "Bye": ("#dcfce7", "#166534"),
                        "Last Place Game": ("#fee2e2", "#991b1b"),
                    }

                    if best_val >= 0.5:
                        bg, fg = pill_colors[best_lbl]
                        num_h = f'<span style="display:inline-block; min-width:44px; text-align:right; font-weight:700; color:#0f172a; margin-right:6px;">&plusmn;{best_val:.0f}%</span>'
                        return f'<div>{num_h}{_pill(best_lbl, bg, fg)}</div>', best_val
                    if bye_locked:
                        return f'<div>{_pill("Bye Locked", "#f0fdf4", "#15803d", "border:1px solid #bbf7d0; min-width:162px;")}</div>', 0.0
                    if lp_locked:
                        return f'<div>{_pill("Last Place Locked", "#fef2f2", "#b91c1c", "border:1px solid #fecaca; min-width:162px;")}</div>', 0.0
                    s_win = str(win_ml).strip()
                    if s_win == "CLINCHED":
                        return f'<div>{_pill("Playoffs Clinched", "#f0fdf4", "#15803d", "border:1px solid #bbf7d0; min-width:162px;")}</div>', 0.0
                    if s_win == "ELIM":
                        return f'<div>{_pill("Eliminated", "#f1f5f9", "#64748b", "min-width:162px;")}</div>', 0.0
                    if best_val > 0.0:
                        bg, fg = pill_colors[best_lbl]
                        num_h = f'<span style="display:inline-block; min-width:44px; text-align:right; font-weight:700; color:#0f172a; margin-right:6px;">&plusmn;&lt;1%</span>'
                        return f'<div>{num_h}{_pill(best_lbl, bg, fg)}</div>', best_val
                    return f'<div>{_pill("No Stakes", "#f1f5f9", "#64748b", "min-width:162px;")}</div>', 0.0

                def _fmt_h2h_and_streak(tm_a, tm_b):
                    h_g = games[
                        (games['Team_Name'] == tm_a) &
                        (games['Opponent_Team_Name'] == tm_b) &
                        (games['Game_Type'].isin([1, 2]))
                    ].sort_values(['Season_Num', 'Week_Num', 'Game_Type'])
                    if h_g.empty:
                        return "First Meeting"
                    wa = int(h_g['W'].sum())
                    la = int(h_g['L'].sum())
                    ta = int(h_g['T'].sum())
                    t_sfx = f"-{ta}" if ta > 0 else ""
                    if wa > la:
                        rec_part = f"{tm_a} {wa}-{la}{t_sfx}"
                    elif la > wa:
                        rec_part = f"{tm_b} {la}-{wa}{t_sfx}"
                    else:
                        rec_part = f"Tied {wa}-{la}{t_sfx}"
                    res_seq = ['A' if r['W'] == 1 else ('B' if r['L'] == 1 else 'T') for _, r in h_g.iterrows()]
                    last_r = res_seq[-1]
                    st_cnt = 0
                    for rv in reversed(res_seq):
                        if rv == last_r:
                            st_cnt += 1
                        else:
                            break
                    if last_r == 'T':
                        return f"{rec_part} (T{st_cnt})"
                    st_owner = tm_a if last_r == 'A' else tm_b
                    return f"{rec_part} ({st_owner} W{st_cnt})"

                nw_rows = []
                for item in next_wk_lev:
                    t1 = item['Team_1']
                    t2 = item['Team_2']
                    r1 = rec_lookup.get(t1, '')
                    r2 = rec_lookup.get(t2, '')
                    t1_html, s1 = _fmt_team_best_swing(t1, item, 'Team_1')
                    t2_html, s2 = _fmt_team_best_swing(t2, item, 'Team_2')
                    m_html = (
                        '<div style="display:flex; flex-direction:column; gap:4px; line-height:22px;">'
                        f'<div><strong style="color:#0f172a;">{t1}</strong> <span style="color:#64748b; font-size:12px;">({r1})</span></div>'
                        f'<div><strong style="color:#0f172a;">{t2}</strong> <span style="color:#64748b; font-size:12px;">({r2})</span></div>'
                        '</div>'
                    )
                    sw_html = (
                        '<div style="display:flex; flex-direction:column; gap:4px; line-height:22px; align-items:center;">'
                        f'{t1_html}{t2_html}'
                        '</div>'
                    )
                    h2h_txt = _fmt_h2h_and_streak(t1, t2)
                    h2h_cell = make_matchup_link(h2h_txt, t1, t2) if h2h_txt != "First Meeting" else h2h_txt
                    nw_rows.append({
                        'Matchup': m_html,
                        'Key Odds Swing': sw_html,
                        'All-Time H2H': h2h_cell,
                        '_tot_swing': s1 + s2
                    })
                nw_df = pd.DataFrame(nw_rows).sort_values('_tot_swing', ascending=False).drop(columns=['_tot_swing']).reset_index(drop=True)
                render_html_table(nw_df, left_align_cols=['Matchup'])
                st.caption("Shows each team's highest-impact win/loss swing across Playoffs, First-Round Bye, or Last Place Game odds.")
            else:
                po_26 = games[(games['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip() == '2026') & (games['Game_Type'] == 2)]
                max_po_26 = int(po_26['Week_Num'].max()) if not po_26.empty else 0
                if max_po_26 == 0:
                    st.markdown("### Week 15 Postseason Matchups")
                    reg_26 = games[(games['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip() == '2026') & (games['Game_Type'] == 1)].copy()
                    if not reg_26.empty:
                        st_26 = reg_26.groupby('Team_Name').agg(
                            W=('W', 'sum'), L=('L', 'sum'), T=('T', 'sum'), PF=('Actual_Points', 'sum')
                        ).reset_index()
                        st_26['GP'] = st_26['W'] + st_26['L'] + st_26['T']
                        st_26['WP'] = (st_26['W'] + 0.5 * st_26['T']) / st_26['GP'].replace(0, 1)
                        st_26 = st_26.sort_values(['WP', 'PF'], ascending=[False, False]).reset_index(drop=True)
                        if len(st_26) >= 12:
                            def _s_rec(i):
                                r = st_26.iloc[i]
                                return f"{int(r['W'])}-{int(r['L'])}" + (f"-{int(r['T'])}" if int(r['T']) > 0 else "")
                            po_pairs = [
                                ("Quarterfinal 1", 2, 5),
                                ("Quarterfinal 2", 3, 4),
                                ("Last Place Game", 10, 11),
                            ]
                            po_rows = []
                            def _fmt_h2h_po(a, b):
                                sub = games[
                                    (games['Team_Name'] == a) &
                                    (games['Opponent_Team_Name'] == b) &
                                    (games['Game_Type'].isin([1, 2]))
                                ].sort_values(['Season_Num', 'Week_Num'])
                                if sub.empty:
                                    return "First Meeting"
                                wa, la, ta = int(sub['W'].sum()), int(sub['L'].sum()), int(sub['T'].sum())
                                t_suf = f"-{ta}" if ta > 0 else ""
                                if wa > la:
                                    rec = f"{a} {wa}-{la}{t_suf}"
                                elif la > wa:
                                    rec = f"{b} {la}-{wa}{t_suf}"
                                else:
                                    rec = f"Tied {wa}-{la}{t_suf}"
                                st_tm, st_cnt = None, 0
                                for _, r in sub.iloc[::-1].iterrows():
                                    cur = a if r['W'] == 1 else (b if r['L'] == 1 else None)
                                    if not cur:
                                        break
                                    if st_tm is None:
                                        st_tm, st_cnt = cur, 1
                                    elif cur == st_tm:
                                        st_cnt += 1
                                    else:
                                        break
                                return f"{rec} ({st_tm} W{st_cnt})" if (st_tm and st_cnt >= 2) else rec

                            for lbl, i1, i2 in po_pairs:
                                t1, t2 = str(st_26.iloc[i1]['Team_Name']), str(st_26.iloc[i2]['Team_Name'])
                                h2h_txt = _fmt_h2h_po(t1, t2)
                                h2h_cell = make_matchup_link(h2h_txt, t1, t2) if h2h_txt != "First Meeting" else h2h_txt
                                m_html = f"<b>#{i1+1} {t1}</b> ({_s_rec(i1)}) vs. <b>#{i2+1} {t2}</b> ({_s_rec(i2)})"
                                po_rows.append({'Round': lbl, 'Matchup': m_html, 'All-Time H2H': h2h_cell})
                            render_html_table(pd.DataFrame(po_rows), left_align_cols=['Matchup'])
                            b1, b2 = str(st_26.iloc[0]['Team_Name']), str(st_26.iloc[1]['Team_Name'])
                            st.caption(f"**First-Round Byes:** #1 {b1} ({_s_rec(0)}) & #2 {b2} ({_s_rec(1)}). Visit the **Playoffs** tab for the full bracket.")
                else:
                    st.markdown("### 2026 Postseason")
                    st.info(f"2026 Playoffs in progress (through Week {max_po_26}). Visit the **Playoffs** tab to view the bracket and results.")

elif active_tab == "Franchise":
    c_f1, c_f2 = st.columns([1.5, 3.5])
    with c_f1:
        selected_team = st.selectbox("Select Manager", teams, label_visibility="collapsed")
    with c_f2:
        fran_view = st.radio(
            "Franchise View:",
            ["Season-by-Season", "Franchise Facts", "Franchise Records", "Playoff Game Log", "Head-to-Head vs. All Opponents", "Starter Scoring & NFL Breakdown"],
            horizontal=True,
            label_visibility="collapsed",
            key="fran_sub_view"
        )
    st.write("---")

    mgr_games = games[games['Team_Name'] == selected_team].sort_values(['Season_Num', 'Week_Num']).copy()
    mgr_games['Result'] = mgr_games.apply(lambda x: 'W' if x['W'] else ('L' if x['L'] else 'T'), axis=1)

    reg_season = mgr_games[mgr_games['Game_Type'] == 1]
    playoffs = mgr_games[mgr_games['Game_Type'] == 2]

    tw, tl, tt = reg_season['W'].sum(), reg_season['L'].sum(), reg_season['T'].sum()
    win_pct = tw / (tw + tl + tt) if (tw + tl + tt) > 0 else 0.0
    win_pct_str = f"{win_pct:.3f}".replace("0.", ".", 1) if win_pct < 1 else f"{win_pct:.3f}"

    high_score_str = f"{mgr_games.loc[mgr_games['Actual_Points'].idxmax()]['Actual_Points']:.1f} ({str(mgr_games.loc[mgr_games['Actual_Points'].idxmax()]['Season']).replace('.0','')}, W{mgr_games.loc[mgr_games['Actual_Points'].idxmax()]['Week']})" if not mgr_games.empty else "N/A"

    comp_games = mgr_games[mgr_games['Game_Type'].isin([1, 2])]
    if not comp_games.empty:
        comp_valid = comp_games[comp_games['Actual_Points'] > 0]
        low_score_str = f"{comp_valid.loc[comp_valid['Actual_Points'].idxmin()]['Actual_Points']:.1f} ({str(comp_valid.loc[comp_valid['Actual_Points'].idxmin()]['Season']).replace('.0','')}, W{comp_valid.loc[comp_valid['Actual_Points'].idxmin()]['Week']})" if not comp_valid.empty else "N/A"
        valid_opp = comp_games[comp_games['Opponent_Team_Name'].str.upper() != 'CAM']
        if not valid_opp.empty:
            opp_stats = valid_opp.groupby('Opponent_Team_Name').agg(W=('W', 'sum'), L=('L', 'sum'), T=('T', 'sum')).reset_index()
            opp_stats['Games'] = opp_stats['W'] + opp_stats['L'] + opp_stats['T']
            opp_stats = opp_stats[opp_stats['Games'] > 0]
            if not opp_stats.empty:
                opp_stats['Win %'] = opp_stats['W'] / opp_stats['Games']
                def fmt_opp(df_sub):
                    recs = [f"{int(r['W'])}-{int(r['L'])}" + (f"-{int(r['T'])}" if r['T']>0 else "") for _, r in df_sub.iterrows()]
                    return f"{', '.join(df_sub['Opponent_Team_Name'])} ({recs[0]})" if len(set(recs))==1 else ", ".join([f"{r['Opponent_Team_Name']} ({rec})" for (_, r), rec in zip(df_sub.iterrows(), recs)])
                easiest_str = fmt_opp(opp_stats[opp_stats['Win %'] == opp_stats['Win %'].max()])
                toughest_str = fmt_opp(opp_stats[opp_stats['Win %'] == opp_stats['Win %'].min()])
            else: easiest_str, toughest_str = "N/A", "N/A"
        else: easiest_str, toughest_str = "N/A", "N/A"
    else: low_score_str, easiest_str, toughest_str = "N/A", "N/A", "N/A"

    pw, pl, pt = playoffs['W'].sum(), playoffs['L'].sum(), playoffs['T'].sum()
    champs = sorted([str(s).replace('.0', '') for s in playoffs[playoffs['Playoff_Round'].astype(str).str.strip().str.lower().isin(['finals', 'championship']) & (playoffs['W'] == 1)]['Season'].unique()])
    champ_str = f"{len(champs)} ({', '.join(champs)})" if champs else "0"

    longest_w, w_span, longest_l, l_span = get_detailed_streaks(comp_games)

    if not rs_ranks_df.empty and 'Team_Name' in rs_ranks_df.columns:
        rs_team = rs_ranks_df[rs_ranks_df['Team_Name'] == selected_team].copy()
    else:
        rs_team = pd.DataFrame(columns=['Team_Name', 'Season', 'RS_Rank'])

    playoff_apps, playoff_byes = 0, 0
    for _, row in rs_team.iterrows():
        szn = str(row['Season']).strip()
        if szn.isdigit() and szn in completed_playoff_seasons:
            s_int, rk = int(szn), float(row['RS_Rank'])
            if pd.notnull(rk):
                if (s_int == 2017 and rk <= 4) or (s_int > 2017 and rk <= 6): playoff_apps += 1
                if s_int >= 2018 and rk <= 2: playoff_byes += 1

    top_pos_all_time = {'QB': 'N/A', 'RB': 'N/A', 'WR': 'N/A', 'TE': 'N/A', 'D/ST': 'N/A', 'K': 'N/A'}
    top_per_szn = {'QB': {}, 'RB': {}, 'WR': {}, 'TE': {}}
    if not box_df.empty:
        slot_c = 'Slot' if 'Slot' in box_df.columns else ('Lineup_Slot' if 'Lineup_Slot' in box_df.columns else 'Position')
        name_c = 'Player_Name' if 'Player_Name' in box_df.columns else 'Player'
        pts_c = 'Actual_Points' if 'Actual_Points' in box_df.columns else 'Points'
        pos_c = 'Position' if 'Position' in box_df.columns else ('Pos' if 'Pos' in box_df.columns else slot_c)

        el_g = games[games['Game_Type'].isin([1, 2, 4])][['Season', 'Week', 'Team_Name']].drop_duplicates()
        el_g['Season'] = el_g['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        el_g['Week'] = pd.to_numeric(el_g['Week'], errors='coerce').fillna(0).astype(int)

        b_team_df = box_df[box_df['Team_Name'] == selected_team].copy()
        b_team_df['Season'] = b_team_df['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        b_team_df['Week'] = pd.to_numeric(b_team_df['Week'], errors='coerce').fillna(0).astype(int)
        starters = b_team_df[~b_team_df[slot_c].astype(str).str.strip().str.upper().isin(['BE', 'IR', 'BENCH'])]
        counted = pd.merge(starters, el_g, on=['Season', 'Week', 'Team_Name'], how='inner')
        if not counted.empty:
            counted[pts_c] = pd.to_numeric(counted[pts_c], errors='coerce').fillna(0)
            def clean_p(v):
                p = str(v).strip().upper()
                if p in ['K', 'PK']: return 'K'
                if p in ['D/ST', 'DST', 'DEF', 'DP']: return 'D/ST'
                return p
            counted['Clean_Pos'] = counted[pos_c].apply(clean_p)
            for p_target in ['QB', 'RB', 'WR', 'TE', 'D/ST', 'K']:
                sub_pos = counted[counted['Clean_Pos'] == p_target]
                if not sub_pos.empty:
                    tot = sub_pos.groupby(name_c)[pts_c].sum().reset_index().sort_values(pts_c, ascending=False)
                    if not tot.empty: top_pos_all_time[p_target] = f"{tot.iloc[0][name_c]} ({tot.iloc[0][pts_c]:,.1f} pts)"
            for p_target in ['QB', 'RB', 'WR', 'TE']:
                sub_pos = counted[counted['Clean_Pos'] == p_target]
                if not sub_pos.empty:
                    s_totals = sub_pos.groupby(['Season', name_c])[pts_c].sum().reset_index().sort_values(['Season', pts_c], ascending=[True, False]).drop_duplicates(subset=['Season'])
                    top_per_szn[p_target] = dict(zip(s_totals['Season'], s_totals.apply(lambda r: f"{r[name_c]} ({r[pts_c]:,.1f})", axis=1)))

    if fran_view == "Franchise Facts":
        st.write(f"### {selected_team} - Franchise Facts")
        c1, c2, c3 = st.columns(3)
        with c1:
            st.markdown(f"**Championships:** {champ_str}")
            st.markdown(f"**Reg. Season Record:** {tw}-{tl}-{tt} ({win_pct_str})")
            st.markdown(f"**Playoff Record:** {pw}-{pl}-{pt}")
            st.markdown(f"**Playoff Appearances:** {playoff_apps}")
            st.markdown(f"**Playoff Byes:** {playoff_byes}")
            st.markdown(f"**Weekly Bags Won:** {mgr_games['Is_High_Scorer'].sum()}")
        with c2:
            st.markdown(f"**Highest Scoring Game:** {high_score_str}")
            st.markdown(f"**Lowest Scoring Game:** {low_score_str}")
            st.markdown(f"**Easiest Opponent:** {easiest_str}")
            st.markdown(f"**Toughest Opponent:** {toughest_str}")
            st.markdown(f"**Longest Win Streak:** {longest_w} games ({w_span})")
            st.markdown(f"**Longest Losing Streak:** {longest_l} games ({l_span})")
        with c3:
            st.markdown(f"**Top Scoring QB:** {top_pos_all_time['QB']}")
            st.markdown(f"**Top Scoring RB:** {top_pos_all_time['RB']}")
            st.markdown(f"**Top Scoring WR:** {top_pos_all_time['WR']}")
            st.markdown(f"**Top Scoring TE:** {top_pos_all_time['TE']}")
            st.markdown(f"**Top Scoring D/ST:** {top_pos_all_time['D/ST']}")
            st.markdown(f"**Top Scoring K:** {top_pos_all_time['K']}")

    elif fran_view == "Season-by-Season":
        st.write("### Season-by-Season (Regular Season)")
        szn_stats = reg_season.groupby('Season').agg(W=('W', 'sum'), L=('L', 'sum'), T=('T', 'sum'), PF=('Actual_Points', 'sum'), PA=('Opp_Points', 'sum')).reset_index()
        szn_stats['Win %'] = (szn_stats['W'] / (szn_stats['W'] + szn_stats['L'] + szn_stats['T'])).fillna(0).apply(lambda x: f"{x:.3f}".replace("0.", ".", 1) if x < 1 else f"{x:.3f}")
        szn_stats['Games'] = szn_stats['W'] + szn_stats['L'] + szn_stats['T']
        szn_stats['PF/G'] = (szn_stats['PF'] / szn_stats['Games']).apply(lambda x: f"{x:.1f}")
        szn_stats['PA/G'] = (szn_stats['PA'] / szn_stats['Games']).apply(lambda x: f"{x:.1f}")
        szn_stats['PF'] = szn_stats['PF'].astype(int)
        szn_stats['PA'] = szn_stats['PA'].astype(int)

        all_reg = games[games['Game_Type'] == 1].copy()
        all_reg['Season_Str'] = all_reg['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        pf_ranks = all_reg.groupby(['Season_Str', 'Team_Name'])['Actual_Points'].sum().groupby('Season_Str').rank(ascending=False, method='min').astype(int).reset_index()
        pa_ranks = all_reg.groupby(['Season_Str', 'Team_Name'])['Opp_Points'].sum().groupby('Season_Str').rank(ascending=False, method='min').astype(int).reset_index()
        pf_team = pf_ranks[pf_ranks['Team_Name'] == selected_team].rename(columns={'Season_Str': 'Season', 'Actual_Points': 'PF Rank'})
        pa_team = pa_ranks[pa_ranks['Team_Name'] == selected_team].rename(columns={'Season_Str': 'Season', 'Opp_Points': 'PA Rank'})
        szn_stats = pd.merge(pd.merge(szn_stats, pf_team[['Season', 'PF Rank']], on='Season', how='left'), pa_team[['Season', 'PA Rank']], on='Season', how='left')

        szn_stats['Playoff Outcome'] = [
            get_franchise_playoff_outcome_html(playoffs[playoffs['Season'] == s])
            for s in szn_stats['Season']
        ]
        mgr_games['Season_Str'] = mgr_games['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        szn_stats['Weekly Bags'] = szn_stats['Season'].map(mgr_games.groupby('Season_Str')['Is_Weekly_First'].sum().to_dict()).fillna(0).astype(int)

        all_reg['Weekly_Min'] = all_reg.groupby(['Season_Str', 'Week_Num'])['Actual_Points'].transform('min')
        all_reg['Is_Weekly_Last'] = (all_reg['Actual_Points'] == all_reg['Weekly_Min']).astype(int)
        lp_by_szn = all_reg[all_reg['Team_Name'] == selected_team].groupby('Season_Str')['Is_Weekly_Last'].sum().to_dict()
        szn_stats['Weekly Last Place Finishes'] = szn_stats['Season'].apply(lambda s: int(lp_by_szn.get(str(s).replace('.0', '').strip(), 0)))

        all_reg['Weekly_Rank'] = all_reg.groupby(['Season_Str', 'Week_Num'])['Actual_Points'].rank(ascending=False, method='average')
        all_reg['Weekly_PA_Rank'] = all_reg.groupby(['Season_Str', 'Week_Num'])['Opp_Points'].rank(ascending=False, method='average')
        all_reg['N_Teams'] = all_reg.groupby(['Season_Str', 'Week_Num'])['Team_Name'].transform('count')
        all_reg['Exp_Win'] = all_reg.apply(lambda r: (r['N_Teams'] - r['Weekly_Rank']) / (r['N_Teams'] - 1) if r['N_Teams'] > 1 else 0.0, axis=1)
        xw = all_reg.groupby(['Season_Str', 'Team_Name']).agg(
            Exp_Win_Total=('Exp_Win', 'sum'),
            Avg_Wk_PF_Rk_Num=('Weekly_Rank', 'mean'),
            Avg_Wk_PA_Rk_Num=('Weekly_PA_Rank', 'mean')
        ).reset_index()
        xw_team = xw[xw['Team_Name'] == selected_team].rename(columns={'Season_Str': 'Season'})
        szn_stats = pd.merge(szn_stats, xw_team[['Season', 'Exp_Win_Total', 'Avg_Wk_PF_Rk_Num', 'Avg_Wk_PA_Rk_Num']], on='Season', how='left')
        szn_stats['Avg Wk PF Rk'] = szn_stats['Avg_Wk_PF_Rk_Num'].apply(lambda x: f"{float(x):.2f}" if pd.notna(x) else "-")
        szn_stats['Avg Wk PA Rk'] = szn_stats['Avg_Wk_PA_Rk_Num'].apply(lambda x: f"{float(x):.2f}" if pd.notna(x) else "-")
        szn_stats['Expected Wins'] = szn_stats['Exp_Win_Total'].fillna(0).apply(lambda x: f"{x:.1f}")
        szn_stats['Luck Factor'] = szn_stats.apply(lambda r: "0.0" if pd.isna(r['Exp_Win_Total']) or abs(r['W']-r['Exp_Win_Total'])<0.05 else f"{r['W']-r['Exp_Win_Total']:+.1f}", axis=1)

        finish_map = get_div_and_overall_finish_map(games, rs_ranks_df)
        szn_stats['Standings Finish'] = szn_stats['Season'].apply(lambda s: finish_map.get((str(s).replace('.0','').strip(), selected_team), ""))

        # Compute per-season Max Win Streak (W#) and Max Loss Streak (L#) for this manager
        w_st_df, l_st_df = get_all_streaks_records(games[games['Team_Name'] == selected_team])
        max_w_by_szn = w_st_df.groupby('Season')['Length'].max().to_dict() if not w_st_df.empty else {}
        max_l_by_szn = l_st_df.groupby('Season')['Length'].max().to_dict() if not l_st_df.empty else {}
        szn_stats['Longest Win Streak'] = szn_stats['Season'].apply(lambda s: f"W{int(max_w_by_szn[str(s).replace('.0','').strip()])}" if str(s).replace('.0','').strip() in max_w_by_szn else "-")
        szn_stats['Longest Losing Streak'] = szn_stats['Season'].apply(lambda s: f"L{int(max_l_by_szn[str(s).replace('.0','').strip()])}" if str(s).replace('.0','').strip() in max_l_by_szn else "-")

        for p in ['QB', 'RB', 'WR', 'TE']:
            szn_stats[f'Top {p}'] = szn_stats['Season'].map(top_per_szn[p]).fillna("")

        szn_stats['Season_Sort'] = pd.to_numeric(szn_stats['Season'], errors='coerce').fillna(0)
        szn_stats = szn_stats.sort_values('Season_Sort', ascending=False).reset_index(drop=True)
        disp_cols = [
            'Season', 'W', 'L', 'Standings Finish', 'Playoff Outcome',
            'PF', 'PF/G', 'PF Rank', 'Avg Wk PF Rk', 'PA', 'PA/G', 'PA Rank', 'Avg Wk PA Rk',
            'Expected Wins', 'Luck Factor', 'Weekly Bags', 'Weekly Last Place Finishes',
            'Longest Win Streak', 'Longest Losing Streak', 'Top QB', 'Top RB', 'Top WR', 'Top TE'
        ]
        hl_cells = lambda row: ['background-color: #ebebeb; color: #888888;' if (str(row.get('Season','')).strip() in ['2017', '2018'] and c == 'Weekly Bags') else '' for c in row.index]
        render_html_table(szn_stats[disp_cols], hl_cells)

    elif fran_view == "Playoff Game Log":
        st.write("### Playoff Game Log")
        po_disp = playoffs.sort_values(['Season_Num', 'Week_Num'], ascending=[False, False]).copy()
        if not po_disp.empty:
            po_disp['Season'] = po_disp['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
            po_disp['Score'] = po_disp.apply(
                lambda r: make_box_link(f"{float(r['Actual_Points']):.1f} - {float(r['Opp_Points']):.1f}", r['Season'], r['Week'], selected_team),
                axis=1
            )
            render_html_table(po_disp[['Season', 'Week', 'Playoff_Round', 'Opponent_Team_Name', 'Result', 'Score']].rename(columns={'Opponent_Team_Name': 'Opponent', 'Playoff_Round': 'Round'}))
        else:
            st.write("No playoff appearances on record.")

    elif fran_view == "Franchise Records":
        st.write(f"### {selected_team} — Franchise Record Book")
        fr_rec_sel = st.radio(
            "Select Franchise Record:",
            [
                "Top 10 Highest Scores",
                "Top 10 Lowest Scores",
                "Biggest Blowout Wins",
                "Biggest Blowout Losses",
                "Closest Games",
                "Highest Scoring Players",
                "Weekly Bag Weeks",
                "Weekly Last Place Weeks",
                "Negative Starters",
                "Zero-Point Starters",
                "Age Records"
            ],
            horizontal=True,
            key="fran_indiv_rec_sel"
        )
        st.write("---")

        cg_fr = comp_games.copy()
        cg_fr['Season_Str'] = cg_fr['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        cg_fr['Type'] = cg_fr['Game_Type'].map({1: 'Regular Season', 2: 'Playoffs'}).fillna('Other')
        cg_fr['Signed_Margin'] = cg_fr['Actual_Points'] - cg_fr['Opp_Points']
        cg_fr['Abs_Margin'] = cg_fr['Signed_Margin'].abs()

        def _fmt_game_tbl(sub_df, show_margin=True):
            if sub_df.empty:
                st.info("No qualifying games found.")
                return
            d_out = sub_df.reset_index(drop=True).copy()
            d_out['Rank'] = d_out.index + 1
            d_out['Points'] = d_out.apply(lambda r: make_box_link(f"{float(r['Actual_Points']):.1f}", r['Season_Str'], r['Week'], selected_team), axis=1)
            d_out['Opp Pts'] = d_out.apply(lambda r: make_box_link(f"{float(r['Opp_Points']):.1f}", r['Season_Str'], r['Week'], r['Opponent_Team_Name']), axis=1)
            d_out['Margin'] = d_out['Signed_Margin'].apply(lambda x: f"{float(x):+.1f}")
            cols_g = ['Rank', 'Season_Str', 'Week', 'Type', 'Opponent_Team_Name', 'Result', 'Points', 'Opp Pts']
            if show_margin:
                cols_g.append('Margin')
            render_html_table(d_out[cols_g].rename(columns={'Season_Str': 'Season', 'Opponent_Team_Name': 'Opponent'}))

        if fr_rec_sel == "Top 10 Highest Scores":
            _fmt_game_tbl(cg_fr.sort_values('Actual_Points', ascending=False).head(10))
        elif fr_rec_sel == "Top 10 Lowest Scores":
            _fmt_game_tbl(cg_fr[cg_fr['Actual_Points'] > 0].sort_values('Actual_Points', ascending=True).head(10))
        elif fr_rec_sel == "Biggest Blowout Wins":
            _fmt_game_tbl(cg_fr[cg_fr['W'] == 1].sort_values('Signed_Margin', ascending=False).head(10))
        elif fr_rec_sel == "Biggest Blowout Losses":
            _fmt_game_tbl(cg_fr[cg_fr['L'] == 1].sort_values('Signed_Margin', ascending=True).head(10))
        elif fr_rec_sel == "Closest Games":
            _fmt_game_tbl(cg_fr.sort_values(['Abs_Margin', 'Season_Num', 'Week_Num'], ascending=[True, False, False]).head(10))
        elif fr_rec_sel == "Weekly Bag Weeks":
            bags_fr = mgr_games[(mgr_games['Is_Weekly_First'] == 1) & (mgr_games['Season_Num'] >= 2019)].copy()
            if bags_fr.empty:
                st.info(f"{selected_team} has no weekly bags on record (2019+).")
            else:
                bags_fr['Season_Str'] = bags_fr['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
                bags_fr['Type'] = bags_fr['Game_Type'].map({1: 'Regular Season', 2: 'Playoffs', 3: 'Consolation', 4: 'Playoff Bye', 5: 'Last Place Game'}).fillna('Other')
                bags_fr['Signed_Margin'] = bags_fr['Actual_Points'] - bags_fr['Opp_Points']
                _fmt_game_tbl(bags_fr.sort_values(['Season_Num', 'Week_Num'], ascending=[False, False]))
        elif fr_rec_sel == "Weekly Last Place Weeks":
            reg_all_lp = games[(games['Game_Type'] == 1) & (games['Season_Num'] >= 2017)].copy()
            reg_all_lp['Season_Str'] = reg_all_lp['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
            reg_all_lp['Wk_Min'] = reg_all_lp.groupby(['Season_Str', 'Week_Num'])['Actual_Points'].transform('min')
            lp_fr = reg_all_lp[(reg_all_lp['Team_Name'] == selected_team) & (reg_all_lp['Actual_Points'] == reg_all_lp['Wk_Min'])].copy()
            if lp_fr.empty:
                st.info(f"{selected_team} has no weekly last place finishes on record.")
            else:
                lp_fr['Result'] = lp_fr.apply(lambda x: 'W' if x['W'] else ('L' if x['L'] else 'T'), axis=1)
                lp_fr['Type'] = 'Regular Season'
                lp_fr['Signed_Margin'] = lp_fr['Actual_Points'] - lp_fr['Opp_Points']
                _fmt_game_tbl(lp_fr.sort_values(['Season_Num', 'Week_Num'], ascending=[False, False]))
        elif fr_rec_sel in ["Highest Scoring Players", "Negative Starters", "Zero-Point Starters"]:
            if box_df.empty:
                st.info("Box score data not available.")
            else:
                slot_c = 'Slot' if 'Slot' in box_df.columns else ('Lineup_Slot' if 'Lineup_Slot' in box_df.columns else 'Position')
                name_c = 'Player_Name' if 'Player_Name' in box_df.columns else 'Player'
                pts_c = 'Actual_Points' if 'Actual_Points' in box_df.columns else 'Points'
                pos_c = 'Position' if 'Position' in box_df.columns else ('Pos' if 'Pos' in box_df.columns else slot_c)

                b_fr = box_df[box_df['Team_Name'].astype(str).str.strip() == selected_team].copy()
                b_fr['Season_Str'] = b_fr['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
                b_fr['Week_Num'] = pd.to_numeric(b_fr['Week'], errors='coerce').fillna(0).astype(int)
                b_fr['Pts_Num'] = pd.to_numeric(b_fr[pts_c], errors='coerce').fillna(0.0)
                b_fr = b_fr[~b_fr[slot_c].astype(str).str.strip().str.upper().isin(['BE', 'IR', 'BENCH', 'RES'])].copy()
                keep_b_cols = list(dict.fromkeys(['Season_Str', 'Week_Num', name_c, pos_c, 'Pts_Num']))
                b_fr = b_fr[keep_b_cols].copy()

                el_fr = cg_fr[['Season_Str', 'Week_Num', 'Type', 'Opponent_Team_Name', 'Result', 'Signed_Margin']].drop_duplicates()
                b_fr = pd.merge(b_fr, el_fr, on=['Season_Str', 'Week_Num'], how='inner')

                if fr_rec_sel == "Highest Scoring Players":
                    pos_f_fr = st.selectbox("Position Filter:", ["All Positions", "QB", "RB", "WR", "TE", "D/ST", "K"], key="fran_top_pl_pos")
                    if pos_f_fr != "All Positions":
                        b_fr = b_fr[b_fr[pos_c].astype(str).str.strip().str.upper() == pos_f_fr]
                    top_p = b_fr.sort_values('Pts_Num', ascending=False).head(15).reset_index(drop=True)
                    if top_p.empty:
                        st.info("No player performances found.")
                    else:
                        top_p['Rank'] = top_p.index + 1
                        top_p['Points'] = top_p.apply(lambda r: make_box_link(f"{float(r['Pts_Num']):.1f}", r['Season_Str'], r['Week_Num'], selected_team), axis=1)
                        disp_p = top_p[['Rank', name_c, pos_c, 'Season_Str', 'Week_Num', 'Type', 'Opponent_Team_Name', 'Result', 'Points']].rename(
                            columns={name_c: 'Player', pos_c: 'Pos', 'Season_Str': 'Season', 'Week_Num': 'Week', 'Opponent_Team_Name': 'Opponent'}
                        )
                        render_html_table(disp_p)
                elif fr_rec_sel == "Zero-Point Starters":
                    z_meta_fr = load_zero_starters_meta(os.path.getmtime("zero_starters_meta.json") if os.path.exists("zero_starters_meta.json") else 0.0)
                    zp = b_fr[b_fr['Pts_Num'] == 0.0].copy()
                    if zp.empty:
                        st.info(f"{selected_team} has no zero-point starter games on record.")
                    else:
                        zp['Season_Num'] = pd.to_numeric(zp['Season_Str'], errors='coerce').fillna(0).astype(int)
                        def _fr_z_cls(row):
                            k = f"{row['Season_Str']}|{int(row['Week_Num'])}|{selected_team}|{str(row[name_c]).strip()}"
                            info = z_meta_fr.get(k)
                            if info:
                                return pd.Series([info.get('cat', 'Played (0.0)'), info.get('detail', '')])
                            pos_u = str(row[pos_c]).upper()
                            if pos_u in ['D/ST', 'DST', 'DEF', 'DP']:
                                return pd.Series(['Played (D/ST)', 'Played (D/ST)'])
                            return pd.Series(['Unverified (0.0)', 'Pending snap lookup'])

                        zp[['Category', 'Details']] = zp.apply(_fr_z_cls, axis=1)
                        fr_z_cat = st.radio(
                            "Category Filter:",
                            ["All", "Avoidable (Bye + DNP)", "Bye / No Game", "Injured / Inactive (DNP)", "Played (0.0)", "Played (D/ST)"],
                            horizontal=True,
                            key="fran_zero_cat_sel"
                        )
                        if fr_z_cat == "Avoidable (Bye + DNP)":
                            zp_show = zp[zp['Category'].isin(['Bye / No Game', 'Injured / Inactive (DNP)'])].copy()
                        elif fr_z_cat != "All":
                            zp_show = zp[zp['Category'] == fr_z_cat].copy()
                        else:
                            zp_show = zp.copy()

                        c_bye = int((zp['Category'] == 'Bye / No Game').sum())
                        c_dnp = int((zp['Category'] == 'Injured / Inactive (DNP)').sum())
                        c_pl = int((zp['Category'] == 'Played (0.0)').sum())
                        c_dst = int((zp['Category'] == 'Played (D/ST)').sum())
                        g_uniq = zp_show.drop_duplicates(subset=['Season_Str', 'Week_Num'])
                        zw = int((g_uniq['Result'] == 'W').sum())
                        zl = int((g_uniq['Result'] == 'L').sum())
                        st.markdown(
                            f"**{selected_team} Total 0.0 Starts:** `{len(zp)}` "
                            f"(Bye/No Game: `{c_bye}` · Injured/DNP: `{c_dnp}` · Played 0.0: `{c_pl}` · Played D/ST: `{c_dst}`) | "
                            f"**Filtered Record:** `{zw}-{zl}` (`{zw/max(1,zw+zl)*100:.1f}%`)"
                        )
                        if zp_show.empty:
                            st.info(f"No `{fr_z_cat}` zero-point starts for {selected_team}.")
                        else:
                            zp_show = zp_show.sort_values(['Season_Num', 'Week_Num', name_c], ascending=[False, False, True]).reset_index(drop=True)
                            zp_show['Points'] = zp_show.apply(lambda r: make_box_link("0.0", r['Season_Str'], r['Week_Num'], selected_team), axis=1)
                            zp_show['Margin'] = zp_show['Signed_Margin'].apply(lambda x: f"{float(x):+.1f}")
                            disp_z = zp_show[['Season_Str', 'Week_Num', 'Type', name_c, pos_c, 'Category', 'Details', 'Opponent_Team_Name', 'Result', 'Margin', 'Points']].rename(
                                columns={name_c: 'Player', pos_c: 'Pos', 'Season_Str': 'Season', 'Week_Num': 'Week', 'Opponent_Team_Name': 'Opponent'}
                            )
                            render_html_table(disp_z, left_align_cols=['Player', 'Category', 'Details'])
                else:
                    neg_p = b_fr[b_fr['Pts_Num'] < 0].sort_values(['Pts_Num', 'Season_Str', 'Week_Num'], ascending=[True, False, False]).reset_index(drop=True)
                    if neg_p.empty:
                        st.info(f"{selected_team} has no negative starter games on record.")
                    else:
                        neg_p['Rank'] = neg_p.index + 1
                        neg_p['Points'] = neg_p.apply(lambda r: make_box_link(f"{float(r['Pts_Num']):.1f}", r['Season_Str'], r['Week_Num'], selected_team), axis=1)
                        neg_p['Margin'] = neg_p['Signed_Margin'].apply(lambda x: f"{float(x):+.1f}")
                        disp_n = neg_p[['Rank', name_c, pos_c, 'Season_Str', 'Week_Num', 'Type', 'Opponent_Team_Name', 'Result', 'Margin', 'Points']].rename(
                            columns={name_c: 'Player', pos_c: 'Pos', 'Season_Str': 'Season', 'Week_Num': 'Week', 'Opponent_Team_Name': 'Opponent'}
                        )
                        render_html_table(disp_n)
        elif fr_rec_sel == "Age Records":
            age_p_df, age_l_df = get_age_records(box_df, games, len(box_df))
            st.caption("Calculated from exact player DOB on NFL game date (2019–present; D/ST excluded from lineup averages).")
            fr_age_mode = st.radio(
                "Age Category:",
                ["Oldest Players Started", "Youngest Players Started", "Oldest Avg Starting Lineups", "Youngest Avg Starting Lineups"],
                horizontal=True,
                key="fr_age_mode_sel"
            )
            if fr_age_mode in ["Oldest Players Started", "Youngest Players Started"]:
                fp = age_p_df[age_p_df['Team'] == selected_team].copy() if not age_p_df.empty else pd.DataFrame()
                if fp.empty:
                    st.info("No player age records available for this manager.")
                else:
                    is_old = fr_age_mode.startswith("Oldest")
                    fp = fp.sort_values(['Age_Days', 'Season_Num', 'Week_Num'], ascending=[not is_old, False, False])
                    fp = fp.drop_duplicates(subset=['Player'], keep='first').head(10).reset_index(drop=True)
                    fp['Rank'] = fp.index + 1
                    fp['Age'] = fp.apply(lambda r: f"{r['Age_Yrs']:.2f} ({r['Age_Display']})", axis=1)
                    fp['Pts'] = fp.apply(lambda r: make_box_link(f"{float(r['Pts_Num']):.1f}", r['Season_Str'], r['Week_Num'], selected_team), axis=1)
                    disp_fa = fp[['Rank', 'Player', 'Pos', 'Age', 'Season_Str', 'Week_Num', 'Type', 'Result', 'Pts']].rename(
                        columns={'Season_Str': 'Season', 'Week_Num': 'Week'}
                    )
                    render_html_table(disp_fa, left_align_cols=['Player'])
            else:
                fl = age_l_df[age_l_df['Team'] == selected_team].copy() if not age_l_df.empty else pd.DataFrame()
                if fl.empty:
                    st.info("No lineup age records available for this manager.")
                else:
                    is_old = fr_age_mode.startswith("Oldest")
                    fl = fl.sort_values(['Avg_Age_Yrs', 'Season_Num', 'Week_Num'], ascending=[not is_old, False, False]).head(10).reset_index(drop=True)
                    fl['Rank'] = fl.index + 1
                    fl['Avg Age'] = fl['Avg_Age_Yrs'].apply(lambda x: f"{x:.2f} yrs")
                    fl['Score'] = fl.apply(lambda r: make_box_link(f"{float(r['Team_Pts']):.1f}", r['Season_Str'], r['Week_Num'], selected_team), axis=1)
                    disp_fl = fl[['Rank', 'Season_Str', 'Week_Num', 'Type', 'Avg Age', 'Oldest_Starter', 'Youngest_Starter', 'Result', 'Score']].rename(
                        columns={'Season_Str': 'Season', 'Week_Num': 'Week', 'Oldest_Starter': 'Oldest Starter', 'Youngest_Starter': 'Youngest Starter'}
                    )
                    render_html_table(disp_fl, left_align_cols=['Oldest Starter', 'Youngest Starter'])

    elif fran_view == "Head-to-Head vs. All Opponents":
        st.write("### Head-to-Head vs. All Opponents")
        opp_list = []
        for opp in sorted([t for t in teams if t != selected_team]):
            og = games[(games['Team_Name'] == selected_team) & (games['Opponent_Team_Name'] == opp) & (games['Game_Type'].isin([1, 2]))].sort_values(['Season_Num', 'Week_Num', 'Game_Type'])
            if og.empty: continue
            w_cnt, l_cnt, t_cnt = int(og['W'].sum()), int(og['L'].sum()), int(og['T'].sum())
            tot_g = w_cnt + l_cnt + t_cnt
            wp = w_cnt / tot_g if tot_g > 0 else 0.0
            po_g = og[og['Game_Type'] == 2]
            po_rec = f"{int(po_g['W'].sum())}-{int(po_g['L'].sum())}" + (f"-{int(po_g['T'].sum())}" if po_g['T'].sum()>0 else "") if len(po_g)>0 else "-"
            # Compute active H2H streak from most recent matchup backward
            res_seq = ['W' if r['W'] == 1 else ('L' if r['L'] == 1 else 'T') for _, r in og.iterrows()]
            last_res = res_seq[-1]
            st_len = 0
            for rv in reversed(res_seq):
                if rv == last_res:
                    st_len += 1
                else:
                    break
            active_streak_str = f"{last_res}{st_len}"
            opp_list.append({
                'Opponent': make_matchup_link(opp, selected_team, opp), 'GP': tot_g, 'W': w_cnt, 'L': l_cnt, 'T': t_cnt,
                'Is_Cam': 1 if str(opp).strip().upper() == 'CAM' else 0,
                'Win_Pct_Raw': wp,
                'Win %': f"{wp:.3f}".replace("0.", ".", 1) if wp < 1 else f"{wp:.3f}",
                'Active Streak': active_streak_str,
                'PF': int(round(og['Actual_Points'].sum())),
                'PA': int(round(og['Opp_Points'].sum())),
                'Playoff Record': po_rec
            })
        if opp_list:
            render_html_table(pd.DataFrame(opp_list).sort_values(['Is_Cam', 'Win_Pct_Raw', 'W', 'GP'], ascending=[True, False, False, False])[['Opponent', 'GP', 'W', 'L', 'Win %', 'Active Streak', 'PF', 'PA', 'Playoff Record']])

    elif fran_view == "Starter Scoring & NFL Breakdown":
        render_franchise_starter_breakdown(selected_team, box_df, games, seasons_list)

elif active_tab == "Schedule":
    c1, c2, c3 = st.columns([1.3, 1.3, 2.4])
    s_szn = c1.selectbox("Season", seasons_list, key='sched_szn')
    s_team = c2.selectbox("Manager", teams, key='sched_team')
    sched_mode = c3.radio(
        "Schedule View:",
        ["Team Schedule Log", "Schedule Swap ('What-If') Tool"],
        horizontal=True,
        key="sched_view_mode"
    )
    st.write("---")

    if sched_mode == "Team Schedule Log":
        s_str = str(s_szn).replace('.0', '').strip()
        sched = games[(games['Season'] == s_str) & (games['Team_Name'] == s_team)].sort_values(['Game_Type', 'Week_Num']).copy()
        t_col, o_col = f'{s_team} Score', 'Opponent Score'

        # Compute weekly PF Rank & PA Rank across regular-season weeks for this season
        szn_reg_all = games[(games['Season'] == s_str) & (games['Game_Type'] == 1)].copy()
        pf_rk_map, pa_rk_map = {}, {}
        if not szn_reg_all.empty:
            szn_reg_all['Wk_Int'] = pd.to_numeric(szn_reg_all['Week_Num'], errors='coerce').fillna(0).astype(int)
            szn_reg_all['PF_Rk'] = szn_reg_all.groupby('Wk_Int')['Actual_Points'].rank(ascending=False, method='min').astype(int)
            szn_reg_all['PA_Rk'] = szn_reg_all.groupby('Wk_Int')['Opp_Points'].rank(ascending=False, method='min').astype(int)
            _is_bag_szn = s_str.isdigit() and int(s_str) >= 2019
            for _, rk_r in szn_reg_all.iterrows():
                k_rk = (int(rk_r['Wk_Int']), str(rk_r['Team_Name']).strip())
                _pf_i = int(rk_r['PF_Rk'])
                _pa_i = int(rk_r['PA_Rk'])
                pf_rk_map[k_rk] = f"{format_ordinal(_pf_i)} 💰" if (_pf_i == 1 and _is_bag_szn) else format_ordinal(_pf_i)
                pa_rk_map[k_rk] = f"{format_ordinal(_pa_i)} 💰" if (_pa_i == 1 and _is_bag_szn) else format_ordinal(_pa_i)

        sched_rows_out = []
        played_reg_wks = set()
        if not sched.empty:
            for _, r in sched.iterrows():
                gt_i = int(r['Game_Type'])
                wk_i = int(pd.to_numeric(r['Week'], errors='coerce'))
                if gt_i == 1:
                    played_reg_wks.add(wk_i)
                tm_n = str(r['Team_Name']).strip()
                opp_n = str(r['Opponent_Team_Name']).strip()
                res_s = 'BYE' if gt_i == 4 else ('W' if r['W'] else ('L' if r['L'] else 'T'))
                sched_rows_out.append({
                    '_gt': gt_i,
                    '_wk': wk_i,
                    'Week': wk_i,
                    'Type': {1: 'Regular Season', 2: 'Playoffs', 3: 'Consolation', 4: 'Playoff Bye', 5: 'Last Place Game'}.get(gt_i, ''),
                    'Opponent': opp_n,
                    'Result': res_s,
                    t_col: make_box_link(f"{float(r['Actual_Points']):.1f}", s_str, wk_i, s_team),
                    o_col: make_box_link(f"{float(r['Opp_Points']):.1f}", s_str, wk_i, opp_n) if gt_i != 4 else "-",
                    'Margin': "-" if gt_i == 4 else f"{float(r['Actual_Points']) - float(r['Opp_Points']):+.1f}",
                    'PF Rank': pf_rk_map.get((wk_i, tm_n), "-") if gt_i == 1 else "-",
                    'PA Rank': pa_rk_map.get((wk_i, tm_n), "-") if gt_i == 1 else "-",
                    f'{s_team} Top Scorer': game_top_map.get((s_str, wk_i, tm_n), ""),
                    'Opponent Top Scorer': game_top_map.get((s_str, wk_i, opp_n), "") if opp_n.upper() != 'BYE' else ""
                })

        # Append remaining unplayed regular-season matchups for active 2026 season
        if s_str == "2026":
            try:
                from odds_engine import EXACT_2026_SCHEDULE
                for (u_wk, u_t1, u_t2) in EXACT_2026_SCHEDULE:
                    if int(u_wk) in played_reg_wks:
                        continue
                    if u_t1 == s_team or u_t2 == s_team:
                        u_opp = u_t2 if u_t1 == s_team else u_t1
                        sched_rows_out.append({
                            '_gt': 1,
                            '_wk': int(u_wk),
                            'Week': int(u_wk),
                            'Type': 'Regular Season',
                            'Opponent': u_opp,
                            'Result': '',
                            t_col: '',
                            o_col: '',
                            'Margin': '',
                            'PF Rank': '',
                            'PA Rank': '',
                            f'{s_team} Top Scorer': '',
                            'Opponent Top Scorer': ''
                        })
            except Exception:
                pass

        if sched_rows_out:
            sched_out_df = pd.DataFrame(sched_rows_out).sort_values(['_gt', '_wk']).reset_index(drop=True)
            cols = ['Week', 'Type', 'Opponent', 'Result', t_col, o_col, 'Margin', 'PF Rank', 'PA Rank', f'{s_team} Top Scorer', 'Opponent Top Scorer']
            def _hl_sched(row):
                if str(row.get('Result', '')).strip() == '':
                    return ['color: #64748b;' for _ in row.index]
                return ['font-weight: bold;' if (c == t_col and row['Result'] == 'W') or (c == o_col and row['Result'] == 'L') else '' for c in row.index]
            render_html_table(sched_out_df[cols], _hl_sched)
        else:
            st.write("No schedule found.")
    else:
        s_str = str(s_szn).replace('.0', '').strip()
        reg_szn = games[(games['Season'] == s_str) & (games['Game_Type'] == 1)].copy()
        swap_display_mode = st.radio(
            "What-If View:",
            ["Everyone vs. One Schedule", "One Team vs. Every Schedule", "Full 12x12 Schedule Matrix"],
            horizontal=True,
            key="sched_swap_disp_mode"
        )
        if reg_szn.empty:
            st.info(f"No regular season schedule found for {s_str}.")
        else:
            pts_lookup = dict(zip(zip(reg_szn['Week_Num'].astype(int), reg_szn['Team_Name'].astype(str).str.strip()), reg_szn['Actual_Points'].astype(float)))
            actual_recs = reg_szn.groupby('Team_Name').agg(W=('W', 'sum'), L=('L', 'sum'), T=('T', 'sum'), PF=('Actual_Points', 'sum')).to_dict('index')
            all_szn_teams = sorted(reg_szn['Team_Name'].dropna().unique().tolist())

            if swap_display_mode == "Everyone vs. One Schedule":
                target_sched = reg_szn[reg_szn['Team_Name'] == s_team].sort_values('Week_Num')
                if target_sched.empty:
                    st.info(f"No regular season schedule found for {s_team} in {s_str}.")
                else:
                    st.markdown(f"### What If Everyone Played **{s_team}'s** {s_str} Schedule?")
                    st.caption(f"Shows each manager's hypothetical regular-season record if they faced **{s_team}'s** weekly opponents. Weeks where a manager would face themselves result in a natural Tie (`T`).")
                    target_opps = [(int(r['Week_Num']), str(r['Opponent_Team_Name']).strip()) for _, r in target_sched.iterrows()]
                    swap_rows = []
                    for cand_tm in all_szn_teams:
                        hw, hl, ht, h_pa = 0, 0, 0, 0.0
                        for wk_n, opp_tm in target_opps:
                            cand_pts = pts_lookup.get((wk_n, cand_tm))
                            opp_pts = pts_lookup.get((wk_n, opp_tm))
                            if cand_pts is None or opp_pts is None:
                                continue
                            h_pa += opp_pts
                            if opp_tm == cand_tm or abs(cand_pts - opp_pts) < 1e-6:
                                ht += 1
                            elif cand_pts > opp_pts:
                                hw += 1
                            else:
                                hl += 1
                        gp = hw + hl + ht
                        win_pct = (hw + 0.5 * ht) / gp if gp > 0 else 0.0
                        act = actual_recs.get(cand_tm, {'W': 0, 'L': 0, 'T': 0, 'PF': 0.0})
                        act_w, act_l, act_t = int(act['W']), int(act['L']), int(act['T'])
                        act_str = f"{act_w}-{act_l}" + (f"-{act_t}" if act_t > 0 else "")
                        hyp_str = f"{hw}-{hl}" + (f"-{ht}" if ht > 0 else "")
                        w_diff = (hw + 0.5 * ht) - (act_w + 0.5 * act_t)
                        diff_str = "0.0" if abs(w_diff) < 0.05 else f"{w_diff:+.1f}"
                        swap_rows.append({
                            'Team': cand_tm,
                            f"Record w/ {s_team}'s Schedule": hyp_str,
                            'Hyp_W': hw, 'Hyp_L': hl, 'Hyp_T': ht,
                            'Win_Pct_Num': win_pct,
                            'Win %': f"{win_pct:.3f}".replace("0.", ".", 1) if win_pct < 1 else f"{win_pct:.3f}",
                            'Actual Record': act_str,
                            'Win Delta': diff_str,
                            'PF_Num': float(act['PF']),
                            'PF': f"{float(act['PF']):.1f}",
                            'Hypothetical PA': f"{h_pa:.1f}"
                        })
                    swap_df = pd.DataFrame(swap_rows).sort_values(['Win_Pct_Num', 'Hyp_W', 'PF_Num'], ascending=[False, False, False]).reset_index(drop=True)
                    swap_df['Rank'] = (swap_df.index + 1).map(format_ordinal)
                    disp_swap_cols = ['Rank', 'Team', f"Record w/ {s_team}'s Schedule", 'Win %', 'Actual Record', 'Win Delta', 'PF', 'Hypothetical PA']
                    hl_swap = lambda r: ['background-color: #eff6ff; font-weight: 700;' if str(r.get('Team', '')) == s_team else '' for _ in r.index]
                    render_html_table(swap_df[disp_swap_cols], highlight_fn=hl_swap)
            elif swap_display_mode == "One Team vs. Every Schedule":
                st.markdown(f"### What If **{s_team}** Played Everyone Else's {s_str} Schedule?")
                st.caption(f"Shows **{s_team}'s** hypothetical regular-season record if they played each manager's weekly schedule. Weeks where **{s_team}** would face themselves result in a natural Tie (`T`).")
                s_act = actual_recs.get(s_team, {'W': 0, 'L': 0, 'T': 0, 'PF': 0.0})
                s_act_w, s_act_l, s_act_t = int(s_act['W']), int(s_act['L']), int(s_act['T'])
                sched_by_owner_1 = {
                    tm: [(int(r['Week_Num']), str(r['Opponent_Team_Name']).strip()) for _, r in reg_szn[reg_szn['Team_Name'] == tm].sort_values('Week_Num').iterrows()]
                    for tm in all_szn_teams
                }
                vs_rows = []
                for sched_tm in all_szn_teams:
                    hw, hl, ht, h_pa = 0, 0, 0, 0.0
                    for wk_n, opp_tm in sched_by_owner_1.get(sched_tm, []):
                        my_pts = pts_lookup.get((wk_n, s_team))
                        opp_pts = pts_lookup.get((wk_n, opp_tm))
                        if my_pts is None or opp_pts is None:
                            continue
                        h_pa += opp_pts
                        if opp_tm == s_team or abs(my_pts - opp_pts) < 1e-6:
                            ht += 1
                        elif my_pts > opp_pts:
                            hw += 1
                        else:
                            hl += 1
                    gp = hw + hl + ht
                    win_pct = (hw + 0.5 * ht) / gp if gp > 0 else 0.0
                    hyp_str = f"{hw}-{hl}" + (f"-{ht}" if ht > 0 else "")
                    o_act = actual_recs.get(sched_tm, {'W': 0, 'L': 0, 'T': 0, 'PF': 0.0})
                    o_act_str = f"{int(o_act['W'])}-{int(o_act['L'])}" + (f"-{int(o_act['T'])}" if int(o_act['T']) > 0 else "")
                    w_diff = (hw + 0.5 * ht) - (s_act_w + 0.5 * s_act_t)
                    diff_str = "0.0" if abs(w_diff) < 0.05 else f"{w_diff:+.1f}"
                    vs_rows.append({
                        'Schedule Owner': sched_tm,
                        f"{s_team}'s Record": hyp_str,
                        'Hyp_W': hw,
                        'Win_Pct_Num': win_pct,
                        'Win %': f"{win_pct:.3f}".replace("0.", ".", 1) if win_pct < 1 else f"{win_pct:.3f}",
                        'Win Delta': diff_str,
                        'Owner Actual Record': o_act_str,
                        'Hyp_PA_Num': h_pa,
                        'Hypothetical PA': f"{h_pa:.1f}"
                    })
                vs_df = pd.DataFrame(vs_rows).sort_values(['Win_Pct_Num', 'Hyp_W', 'Hyp_PA_Num'], ascending=[False, False, True]).reset_index(drop=True)
                vs_df['Rank'] = (vs_df.index + 1).map(format_ordinal)
                disp_vs_cols = ['Rank', 'Schedule Owner', f"{s_team}'s Record", 'Win %', 'Win Delta', 'Owner Actual Record', 'Hypothetical PA']
                hl_vs = lambda r: ['background-color: #eff6ff; font-weight: 700;' if str(r.get('Schedule Owner', '')) == s_team else '' for _ in r.index]
                render_html_table(vs_df[disp_vs_cols], highlight_fn=hl_vs)
            else:
                st.markdown(f"### {s_str} Full Schedule Swap Matrix (All Teams vs. All Schedules)")
                st.caption("Rows = **Manager's Actual Weekly Scores**. Columns = **Whose Schedule They Played**. Highlighted diagonal cells show each manager's actual record. Bottom row shows the **average winning %** across all managers playing that schedule (lower = tougher schedule).")
                sched_by_owner = {
                    tm: [(int(r['Week_Num']), str(r['Opponent_Team_Name']).strip()) for _, r in reg_szn[reg_szn['Team_Name'] == tm].sort_values('Week_Num').iterrows()]
                    for tm in all_szn_teams
                }
                col_wp_lists = {tm: [] for tm in all_szn_teams}
                mat_rows = []
                for row_tm in all_szn_teams:
                    r_dict = {'Team (Scores)': row_tm}
                    tot_w_eq = 0.0
                    n_scheds = 0
                    for col_tm in all_szn_teams:
                        hw, hl, ht = 0, 0, 0
                        for wk_n, opp_tm in sched_by_owner.get(col_tm, []):
                            cand_pts = pts_lookup.get((wk_n, row_tm))
                            opp_pts = pts_lookup.get((wk_n, opp_tm))
                            if cand_pts is None or opp_pts is None:
                                continue
                            if opp_tm == row_tm or abs(cand_pts - opp_pts) < 1e-6:
                                ht += 1
                            elif cand_pts > opp_pts:
                                hw += 1
                            else:
                                hl += 1
                        r_dict[col_tm] = f"{hw}-{hl}" + (f"-{ht}" if ht > 0 else "")
                        gp_c = hw + hl + ht
                        if gp_c > 0:
                            col_wp_lists[col_tm].append((hw + 0.5 * ht) / gp_c)
                        tot_w_eq += (hw + 0.5 * ht)
                        n_scheds += 1
                    r_dict['Avg_W_Num'] = tot_w_eq / n_scheds if n_scheds > 0 else 0.0
                    r_dict['Avg Wins'] = f"{r_dict['Avg_W_Num']:.1f}"
                    mat_rows.append(r_dict)
                mat_df = pd.DataFrame(mat_rows).sort_values('Avg_W_Num', ascending=False).reset_index(drop=True)
                sos_row = {'Team (Scores)': 'Schedule Avg Win %', 'Avg Wins': '-'}
                for col_tm in all_szn_teams:
                    wps = col_wp_lists.get(col_tm, [])
                    avg_wp = (sum(wps) / len(wps)) if wps else 0.0
                    sos_row[col_tm] = f"{avg_wp * 100:.1f}%"
                ordered_cols = ['Team (Scores)'] + all_szn_teams + ['Avg Wins']
                mat_disp = pd.concat([mat_df[ordered_cols], pd.DataFrame([sos_row])[ordered_cols]], ignore_index=True)
                hl_mat = lambda r: [
                    'background-color: #f1f5f9; font-weight: 700; border-top: 2px solid #cbd5e1;' if str(r.get('Team (Scores)', '')) == 'Schedule Avg Win %'
                    else ('background-color: #dbeafe; font-weight: 700; color: #1e3a8a;' if c == r['Team (Scores)']
                    else ('font-weight: 700; background-color: #f8fafc;' if c == 'Avg Wins' else ''))
                    for c in r.index
                ]
                render_html_table(mat_disp, highlight_fn=hl_mat)

# ================= TAB 6: BOX SCORES =================
elif active_tab == "Box Scores":
    if box_df.empty:
        st.warning("Player data not found.")
    else:
        c1, c2, c3 = st.columns(3)
        b_season = c1.selectbox("Season", seasons_list, key="b_szn")
        _b_szn_c = str(b_season).replace('.0', '').strip()
        _box_szn = box_df['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        _box_wk = pd.to_numeric(box_df['Week'], errors='coerce')
        weeks = sorted(_box_wk[_box_szn == _b_szn_c].dropna().astype(int).unique().tolist())
        if "b_wk" in st.session_state and st.session_state["b_wk"] not in weeks and weeks:
            st.session_state["b_wk"] = weeks[-1]
        default_wk_idx = (weeks.index(st.session_state["b_wk"]) if ("b_wk" in st.session_state and st.session_state["b_wk"] in weeks) else (len(weeks) - 1 if weeks else 0))
        b_week = c2.selectbox("Week", weeks, index=default_wk_idx, key="b_wk")
        avail_teams = sorted(box_df[(_box_szn == _b_szn_c) & (_box_wk == int(b_week))]['Team_Name'].dropna().unique().tolist())

        if "b_tm" in st.session_state and st.session_state["b_tm"] not in avail_teams and avail_teams:
            st.session_state["b_tm"] = avail_teams[0]

        b_team = c3.selectbox("Manager", avail_teams, key="b_tm")

        # --- Interactive Weekly Matchup Row ---
        b_szn_str = str(b_season).replace('.0', '').strip()
        b_wk_int = int(b_week)

        wk_games = games[
            (games['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip() == b_szn_str) &
            (games['Week_Num'] == b_wk_int)
        ].copy()

        seen_pairs = set()
        matchup_list = []
        for _, r in wk_games.iterrows():
            t1 = str(r['Team_Name']).strip()
            t2 = str(r['Opponent_Team_Name']).strip()
            pair_key = tuple(sorted([t1.upper(), t2.upper()]))
            if pair_key in seen_pairs:
                continue
            seen_pairs.add(pair_key)

            p1 = float(r['Actual_Points'])
            p2 = float(r['Opp_Points'])
            gt = int(r.get('Game_Type', 1))

            if t2.upper() == 'BYE' or gt == 4:
                matchup_list.append({
                    'team1': t1, 'pts1': p1,
                    'team2': 'BYE', 'pts2': 0.0,
                    'is_bye': True
                })
            else:
                if p2 > p1:
                    t1, t2 = t2, t1
                    p1, p2 = p2, p1
                matchup_list.append({
                    'team1': t1, 'pts1': p1,
                    'team2': t2, 'pts2': p2,
                    'is_bye': False
                })

        if matchup_list:
            def set_box_manager(target_mgr):
                st.session_state["b_tm"] = target_mgr

            st.markdown("<div style='height: 4px;'></div>", unsafe_allow_html=True)
            m_cols = st.columns(len(matchup_list))
            for idx, m in enumerate(matchup_list):
                is_active = (b_team in [m['team1'], m['team2']])
                btn_type = "primary" if is_active else "secondary"

                if m['is_bye']:
                    lbl = f"{m['team1']} ({m['pts1']:.1f})  \nBYE"
                else:
                    lbl = f"{m['team1']} {m['pts1']:.1f}  \n{m['team2']} {m['pts2']:.1f}"

                target_mgr = m['team2'] if (b_team == m['team1'] and not m['is_bye']) else m['team1']

                m_cols[idx].button(
                    lbl,
                    key=f"btn_match_{b_szn_str}_{b_wk_int}_{idx}",
                    type=btn_type,
                    use_container_width=True,
                    on_click=set_box_manager,
                    args=(target_mgr,)
                )
            st.markdown("<div style='height: 6px;'></div>", unsafe_allow_html=True)

        if b_team:
            display_box_score(b_season, b_week, b_team, box_df, games)

# ================= TAB 2: MATCHUPS =================
elif active_tab == "Matchups":
    c1, c2 = st.columns(2)
    with c1:
        team_a = st.selectbox("Team A", teams, key="m_team_a")
        team_b = st.selectbox("Team B", [t for t in teams if t != team_a], key="m_team_b")
    h2h = games[(games['Team_Name'] == team_a) & (games['Opponent_Team_Name'] == team_b) & (games['Game_Type'].isin([1, 2, 5]))].copy()
    if not h2h.empty:
        comp_h2h = h2h[h2h['Game_Type'].isin([1, 2])].copy()
        w, l, t = int(comp_h2h['W'].sum()), int(comp_h2h['L'].sum()), int(comp_h2h['T'].sum())
        p_h2h = comp_h2h[comp_h2h['Game_Type'] == 2]
        pw, pl, pt = int(p_h2h['W'].sum()), int(p_h2h['L'].sum()), int(p_h2h['T'].sum())
        tot_gp = w + l + t
        with c2:
            st.write(f"### {team_a} vs. {team_b}")
            if comp_h2h.empty:
                st.markdown("**All-Time Series:** No regular-season or playoff matchups")
            else:
                avg_a = comp_h2h['Actual_Points'].mean()
                avg_b = comp_h2h['Opp_Points'].mean()
                max_a_row = comp_h2h.loc[comp_h2h['Actual_Points'].idxmax()]
                max_b_row = comp_h2h.loc[comp_h2h['Opp_Points'].idxmax()]
                leader = f"{team_a} leads {w}-{l}" if w > l else (f"{team_b} leads {l}-{w}" if l > w else f"Tied {w}-{l}")
                st.markdown(f"**All-Time Series:** {leader}" + (f"-{t}" if t > 0 else ""))
                if len(p_h2h) == 0:
                    st.markdown("**Playoff Record:** No playoff matchups have occurred")
                else:
                    p_lead = f"{team_a} leads {pw}-{pl}" if pw > pl else (f"{team_b} leads {pl}-{pw}" if pl > pw else f"Tied {pw}-{pl}")
                    st.markdown(f"**Playoff Record:** {p_lead}" + (f"-{pt}" if pt > 0 else ""))
                st.markdown(f"**Avg Score:** {team_a} {avg_a:.1f} | {team_b} {avg_b:.1f}")
                st.markdown(
                    f"**Series High Scores:** {team_a} {float(max_a_row['Actual_Points']):.1f} ({str(max_a_row['Season']).replace('.0','')}, W{max_a_row['Week']}) | "
                    f"{team_b} {float(max_b_row['Opp_Points']):.1f} ({str(max_b_row['Season']).replace('.0','')}, W{max_b_row['Week']})"
                )

        m_sub_view = st.radio(
            "Matchup View:",
            ["Head-to-Head Game Log", "Player & Scoring History", "Trade History"],
            horizontal=True,
            key="matchup_sub_view"
        )
        st.write("---")

        h2h = h2h.sort_values(['Season_Num', 'Week_Num'], ascending=[False, False])
        h2h['Season_Str'] = h2h['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()

        if m_sub_view == "Head-to-Head Game Log":
            # Compute weekly regular-season PF Rank across all seasons for 💰 badge (2019+)
            _m_reg = games[games['Game_Type'] == 1].copy()
            _m_pf_rk_map = {}
            if not _m_reg.empty:
                _m_reg['S_Str'] = _m_reg['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
                _m_reg['Wk_I'] = pd.to_numeric(_m_reg['Week_Num'], errors='coerce').fillna(0).astype(int)
                _m_reg['PF_Rk'] = _m_reg.groupby(['S_Str', 'Wk_I'])['Actual_Points'].rank(ascending=False, method='min').astype(int)
                for _, _rr in _m_reg.iterrows():
                    _s_s = _rr['S_Str']
                    _rk_i = int(_rr['PF_Rk'])
                    _bag_ok = _s_s.isdigit() and int(_s_s) >= 2019
                    _m_pf_rk_map[(_s_s, int(_rr['Wk_I']), str(_rr['Team_Name']).strip())] = (
                        f"{format_ordinal(_rk_i)} 💰" if (_rk_i == 1 and _bag_ok) else format_ordinal(_rk_i)
                    )

            h2h['Winner'] = h2h.apply(lambda x: x['Team_Name'] if x['W'] == 1 else (x['Opponent_Team_Name'] if x['L'] == 1 else 'Tie'), axis=1)
            h2h['Type'] = h2h['Game_Type'].map({1: 'Regular Season', 2: 'Playoffs', 5: 'Last Place Game'}).fillna(h2h['Game_Type_Str'])
            if (h2h['Game_Type'] == 5).any():
                st.caption("Last Place Game weeks are shown with raw scores for reference and excluded from All-Time H2H records, averages, and highs.")
            col_a, col_b = f'{team_a} Pts', f'{team_b} Pts'
            rk_col_a, rk_col_b = f'{team_a} PF Rank', f'{team_b} PF Rank'
            h2h[col_a] = h2h.apply(lambda r: make_box_link(f"{float(r['Actual_Points']):.1f}", r['Season_Str'], r['Week'], team_a), axis=1)
            h2h[col_b] = h2h.apply(lambda r: make_box_link(f"{float(r['Opp_Points']):.1f}", r['Season_Str'], r['Week'], team_b), axis=1)
            h2h['Margin'] = h2h['Margin'].apply(lambda x: f"{float(x):.1f}")
            h2h[rk_col_a] = h2h.apply(lambda r: _m_pf_rk_map.get((r['Season_Str'], int(r['Week_Num']), str(team_a).strip()), "-") if int(r['Game_Type']) == 1 else "-", axis=1)
            h2h[rk_col_b] = h2h.apply(lambda r: _m_pf_rk_map.get((r['Season_Str'], int(r['Week_Num']), str(team_b).strip()), "-") if int(r['Game_Type']) == 1 else "-", axis=1)
            h2h[f'{team_a} Top Scorer'] = h2h.apply(lambda r: game_top_map.get((r['Season_Str'], int(r['Week_Num']), str(team_a).strip()), ""), axis=1)
            h2h[f'{team_b} Top Scorer'] = h2h.apply(lambda r: game_top_map.get((r['Season_Str'], int(r['Week_Num']), str(team_b).strip()), ""), axis=1)
            hl = lambda r: ['font-weight: bold;' if (c == col_a and r['Winner'] == team_a) or (c == col_b and r['Winner'] == team_b) else '' for c in r.index]
            render_html_table(h2h[['Season_Str', 'Week', 'Type', 'Winner', col_a, col_b, rk_col_a, rk_col_b, 'Margin', f'{team_a} Top Scorer', f'{team_b} Top Scorer']].rename(columns={'Season_Str': 'Season'}), hl)

        elif m_sub_view == "Player & Scoring History":
            if box_df.empty:
                st.info("No player box score data available.")
            else:
                slot_c = 'Slot' if 'Slot' in box_df.columns else ('Lineup_Slot' if 'Lineup_Slot' in box_df.columns else 'Position')
                name_c = 'Player_Name' if 'Player_Name' in box_df.columns else 'Player'
                pts_c = 'Actual_Points' if 'Actual_Points' in box_df.columns else 'Points'
                pos_c = 'Position' if 'Position' in box_df.columns else ('Pos' if 'Pos' in box_df.columns else slot_c)

                b_sub = box_df.copy()
                b_sub['Season_Str'] = b_sub['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
                b_sub['Week_Num'] = pd.to_numeric(b_sub['Week'], errors='coerce').fillna(0).astype(int)
                b_sub['Team_Str'] = b_sub['Team_Name'].astype(str).str.strip()
                b_sub['Pts_Num'] = pd.to_numeric(b_sub[pts_c], errors='coerce').fillna(0.0)
                b_starters = b_sub[~b_sub[slot_c].astype(str).str.strip().str.upper().isin(['BE', 'IR', 'BENCH'])].copy()

                h2h_keys = h2h[['Season_Str', 'Week_Num']].drop_duplicates()
                h2h_starters = pd.merge(b_starters[b_starters['Team_Str'].isin([team_a, team_b])], h2h_keys, on=['Season_Str', 'Week_Num'], how='inner')

                if h2h_starters.empty:
                    st.info("No starter records found for this matchup.")
                else:
                    st.write("#### Top Single-Game Performances in This Matchup")
                    top_sg = h2h_starters.sort_values('Pts_Num', ascending=False).head(12).copy()
                    top_sg['Points'] = top_sg.apply(lambda r: make_box_link(f"{float(r['Pts_Num']):.1f}", r['Season_Str'], r['Week_Num'], r['Team_Str']), axis=1)
                    top_sg_disp = top_sg[[name_c, pos_c, 'Team_Str', 'Season_Str', 'Week_Num', 'Points']].copy()
                    top_sg_disp.columns = ['Player', 'Pos', 'Manager', 'Season', 'Week', 'Points']
                    render_html_table(top_sg_disp)

                    ca, cb = st.columns(2)
                    for col_obj, mgr_name in [(ca, team_a), (cb, team_b)]:
                        with col_obj:
                            st.write(f"#### {mgr_name}'s Career Leaders vs. {team_b if mgr_name == team_a else team_a}")
                            m_sub = h2h_starters[h2h_starters['Team_Str'] == mgr_name]
                            if not m_sub.empty:
                                agg_p = m_sub.groupby(name_c).agg(
                                    Pos=(pos_c, lambda s: s.mode().iloc[0] if not s.mode().empty else ''),
                                    Starts=('Pts_Num', 'count'),
                                    Total_Pts=('Pts_Num', 'sum'),
                                    Best=('Pts_Num', 'max')
                                ).reset_index().sort_values(['Total_Pts', 'Starts'], ascending=[False, False]).head(10)
                                agg_p['Total Pts'] = agg_p['Total_Pts'].apply(lambda x: f"{float(x):.1f}")
                                agg_p['PPG'] = (agg_p['Total_Pts'] / agg_p['Starts']).apply(lambda x: f"{float(x):.1f}")
                                agg_p['Best Game'] = agg_p['Best'].apply(lambda x: f"{float(x):.1f}")
                                render_html_table(agg_p.rename(columns={name_c: 'Player'})[['Player', 'Pos', 'Starts', 'Total Pts', 'PPG', 'Best Game']])

                    st.write(f"#### Players Who Started for Both {team_a} and {team_b} in This Matchup")
                    a_players = set(h2h_starters[h2h_starters['Team_Str'] == team_a][name_c].dropna().unique())
                    b_players = set(h2h_starters[h2h_starters['Team_Str'] == team_b][name_c].dropna().unique())
                    both_in_h2h = sorted(list(a_players.intersection(b_players)))
                    if both_in_h2h:
                        both_rows = []
                        for pl in both_in_h2h:
                            pa = h2h_starters[(h2h_starters['Team_Str'] == team_a) & (h2h_starters[name_c] == pl)]
                            pb = h2h_starters[(h2h_starters['Team_Str'] == team_b) & (h2h_starters[name_c] == pl)]
                            both_rows.append({
                                'Player': pl,
                                f'{team_a} Starts (Pts)': f"{len(pa)} ({pa['Pts_Num'].sum():.1f} pts - {', '.join(sorted(set(pa['Season_Str'])))})",
                                f'{team_b} Starts (Pts)': f"{len(pb)} ({pb['Pts_Num'].sum():.1f} pts - {', '.join(sorted(set(pb['Season_Str'])))})",
                                'Combined H2H Pts': f"{(pa['Pts_Num'].sum() + pb['Pts_Num'].sum()):.1f}"
                            })
                        render_html_table(pd.DataFrame(both_rows))
                    else:
                        st.caption(f"No player has started on both sides of a head-to-head game between {team_a} and {team_b}. Below are players started by both {team_a} and {team_b} across all games:")

                    all_a = b_starters[b_starters['Team_Str'] == team_a]
                    all_b = b_starters[b_starters['Team_Str'] == team_b]
                    shared_all = sorted(list(set(all_a[name_c].dropna().unique()).intersection(set(all_b[name_c].dropna().unique()))))
                    if shared_all and not both_in_h2h:
                        sh_rows = []
                        for pl in shared_all:
                            pa = all_a[all_a[name_c] == pl]
                            pb = all_b[all_b[name_c] == pl]
                            tot_c = pa['Pts_Num'].sum() + pb['Pts_Num'].sum()
                            sh_rows.append({
                                'Player': pl,
                                f'{team_a} Starts (Pts)': f"{len(pa)} ({pa['Pts_Num'].sum():.1f} pts)",
                                f'{team_b} Starts (Pts)': f"{len(pb)} ({pb['Pts_Num'].sum():.1f} pts)",
                                'Combined_Num': tot_c,
                                'Combined Pts': f"{tot_c:.1f}"
                            })
                        sh_df = pd.DataFrame(sh_rows).sort_values('Combined_Num', ascending=False).head(15)
                        render_html_table(sh_df[['Player', f'{team_a} Starts (Pts)', f'{team_b} Starts (Pts)', 'Combined Pts']])

        elif m_sub_view == "Trade History":
            st.write(f"#### Trade History: {team_a} & {team_b}")
            found_trades = False
            try:
                import value_engine
                _, trades_all = transactions_tab.load_transactions_data(box_df)
                tva_all = value_engine.compute_trade_value_added(trades_all, box_df)
                base_tr = tva_all if not tva_all.empty else trades_all
                if not base_tr.empty:
                    mgr_a = value_engine.map_team_to_mgr(team_a)
                    mgr_b = value_engine.map_team_to_mgr(team_b)
                    m1_norm = base_tr['Manager 1'].apply(value_engine.map_team_to_mgr)
                    m2_norm = base_tr['Manager 2'].apply(value_engine.map_team_to_mgr)
                    tr_sub = base_tr[
                        ((m1_norm == mgr_a) & (m2_norm == mgr_b)) |
                        ((m1_norm == mgr_b) & (m2_norm == mgr_a))
                    ].copy()
                    if not tr_sub.empty:
                        found_trades = True
                        trade_cards = []
                        has_tva = 'M1_Val' in tr_sub.columns
                        for _, r in tr_sub.sort_values(['Season', 'Week'], ascending=[False, False]).iterrows():
                            r_m1 = value_engine.map_team_to_mgr(r['Manager 1'])
                            if r_m1 == mgr_a:
                                a_rec, b_rec = r['Manager 1 Receives'], r['Manager 2 Receives']
                                a_val, b_val = (r['M1_Val'], r['M2_Val']) if has_tva else (None, None)
                            else:
                                a_rec, b_rec = r['Manager 2 Receives'], r['Manager 1 Receives']
                                a_val, b_val = (r['M2_Val'], r['M1_Val']) if has_tva else (None, None)
                            row_d = {
                                'Season': int(r['Season']),
                                'Week': int(r['Week']),
                                f'{team_a} Received': a_rec,
                                f'{team_b} Received': b_rec,
                            }
                            if has_tva:
                                row_d[f'{team_a} Value'] = transactions_tab.fmt_signed(a_val)
                                row_d[f'{team_b} Value'] = transactions_tab.fmt_signed(b_val)
                                row_d['Trade Winner (TVA)'] = r['Trade Winner']
                            trade_cards.append(row_d)
                        t_disp_df = pd.DataFrame(trade_cards)
                        cols_ord = ['Season', 'Week', f'{team_a} Received']
                        if has_tva:
                            cols_ord += [f'{team_a} Value', f'{team_b} Received', f'{team_b} Value', 'Trade Winner (TVA)']
                        else:
                            cols_ord += [f'{team_b} Received']
                        transactions_tab.render_table(t_disp_df[cols_ord], left_align_cols=[f'{team_a} Received', f'{team_b} Received'])
            except Exception as e:
                st.error(f"Could not load trade history: {e}")
            if not found_trades:
                st.info(f"No trades on record between {team_a} and {team_b} (2018-2026).")
    else:
        st.write("No matchups found between these teams.")

elif active_tab == "Standings":
    c_s1, c_s2 = st.columns([1.5, 2.5])
    with c_s1:
        sel_szn = st.selectbox("Select Season", seasons_list, key='stnd_szn')
    szn_str_clean = str(sel_szn).replace('.0', '').strip()
    has_divisions = szn_str_clean in ['2017', '2018', '2019']
    with c_s2:
        if has_divisions:
            stnd_view_mode = st.radio("Standings View:", ["Division View", "Full League"], horizontal=True, key=f"stnd_mode_{szn_str_clean}")
        else:
            stnd_view_mode = "Full League"

    szn_data = games[(games['Season'] == str(sel_szn)) & (games['Game_Type'] == 1)]
    if not szn_data.empty:
        max_wk = int(szn_data['Week_Num'].max())
        sel_wk = st.slider("Standings Through Week:", min_value=1, max_value=max_wk, value=max_wk)
        szn_games = szn_data[szn_data['Week_Num'] <= sel_wk].copy()
        szn_games['Weekly_Rank'] = szn_games.groupby('Week_Num')['Actual_Points'].rank(ascending=False, method='average')
        szn_games['Weekly_PA_Rank'] = szn_games.groupby('Week_Num')['Opp_Points'].rank(ascending=False, method='average')
        szn_games['N_Teams'] = szn_games.groupby('Week_Num')['Team_Name'].transform('count')
        szn_games['Exp_Win'] = szn_games.apply(lambda r: (r['N_Teams'] - r['Weekly_Rank']) / (r['N_Teams'] - 1) if r['N_Teams'] > 1 else 0.0, axis=1)

        def calc_streak(tm_df):
            if tm_df.empty: return ""
            ordered = tm_df.sort_values('Week_Num')
            results = []
            for _, r in ordered.iterrows():
                res = 'W' if r['W'] == 1 else ('L' if r['L'] == 1 else ('T' if r['T'] == 1 else ''))
                if res:
                    results.append(res)
            if not results: return ""
            last = results[-1]
            cnt = 0
            for r in reversed(results):
                if r == last:
                    cnt += 1
                else:
                    break
            return f"{last}{cnt}"

        streaks_dict = szn_games.groupby('Team_Name').apply(calc_streak).to_dict()
        bags_dict = szn_games.groupby('Team_Name')['Is_Weekly_First'].sum().to_dict()

        stnd = szn_games.groupby('Team_Name').agg(
            W=('W', 'sum'), L=('L', 'sum'), T=('T', 'sum'),
            PF=('Actual_Points', 'sum'), PA=('Opp_Points', 'sum'),
            Exp_Win_Total=('Exp_Win', 'sum'),
            Avg_Wk_PF_Rk_Num=('Weekly_Rank', 'mean'),
            Avg_Wk_PA_Rk_Num=('Weekly_PA_Rank', 'mean')
        ).reset_index()

        stnd['GP'] = stnd['W'] + stnd['L'] + stnd['T']
        stnd['Win_Pct_Raw'] = (stnd['W'] / stnd['GP']).fillna(0)
        stnd['PF_Raw'] = stnd['PF']
        stnd = stnd.sort_values(['Win_Pct_Raw', 'PF_Raw'], ascending=[False, False]).reset_index(drop=True)
        stnd['Rank'] = (stnd.index + 1).map(lambda x: f"{x}{'th' if 11 <= x % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(x % 10, 'th')}")
        stnd['Win %'] = stnd['Win_Pct_Raw'].apply(lambda x: f"{x:.3f}".replace("0.", ".", 1) if x < 1 else f"{x:.3f}")
        stnd['Streak'] = stnd['Team_Name'].map(streaks_dict).fillna("")
        stnd['PF/G'] = (stnd['PF'] / stnd['GP']).apply(lambda x: f"{float(x):.1f}")
        stnd['PA/G'] = (stnd['PA'] / stnd['GP']).apply(lambda x: f"{float(x):.1f}")
        stnd['PF'] = stnd['PF'].apply(lambda x: f"{float(x):.1f}")
        stnd['PA'] = stnd['PA'].apply(lambda x: f"{float(x):.1f}")
        stnd['Weekly Bags'] = stnd['Team_Name'].map(bags_dict).fillna(0).astype(int)
        stnd['Avg Wk PF Rk'] = stnd['Avg_Wk_PF_Rk_Num'].apply(lambda x: f"{float(x):.2f}")
        stnd['Avg Wk PA Rk'] = stnd['Avg_Wk_PA_Rk_Num'].apply(lambda x: f"{float(x):.2f}")
        stnd['Expected Wins'] = stnd['Exp_Win_Total'].apply(lambda x: f"{float(x):.1f}")
        stnd['Luck Factor'] = stnd.apply(lambda r: "0.0" if abs(r['W']-r['Exp_Win_Total'])<0.05 else f"{r['W']-r['Exp_Win_Total']:+.1f}", axis=1)

        cols_disp = ['Rank', 'Team_Name', 'W', 'L', 'T', 'Win %', 'Streak', 'PF', 'PF/G', 'Avg Wk PF Rk', 'PA', 'PA/G', 'Avg Wk PA Rk', 'Weekly Bags', 'Expected Wins', 'Luck Factor']
        hl_stnd = lambda row: ['background-color: #ebebeb; color: #888888;' if (szn_str_clean in ['2017', '2018'] and c == 'Weekly Bags') else '' for c in row.index]

        stnd_tab_mode = st.radio(
            "Display Mode:",
            ["Standings & Playoff Odds", "Standings Only", "Playoff Odds & Moneylines Only"],
            horizontal=True,
            key=f"stnd_odds_toggle_{szn_str_clean}"
        )

        div_groups = None
        if has_divisions:
            if szn_str_clean == '2017':
                div_groups = [
                    ("Non-Cortland", ["Cav", "Jack", "Eli", "David", "Cam"]),
                    ("Cortland", ["Max", "Austin", "Sean", "Keith", "Matt"])
                ]
            else:
                g18 = games[(games['Season'] == '2018') & (games['Game_Type'] == 1)].groupby('Team_Name')['W'].sum().to_dict()
                g19 = games[(games['Season'] == '2019') & (games['Game_Type'] == 1)].groupby('Team_Name')['W'].sum().to_dict()
                mas_teams = {"Jack", "Keith", "Austin", "Noah"}
                non_mas_teams = {"Cav", "Matt", "Sean"}
                for tm_cand in stnd['Team_Name'].unique():
                    if tm_cand in mas_teams or tm_cand in non_mas_teams:
                        continue
                    w18, w19 = g18.get(tm_cand, -1), g19.get(tm_cand, -1)
                    if w19 in (10, 6, 5) or w18 == 3:
                        mas_teams.add(tm_cand)
                    elif w19 == 7 or (w18 == 9 and w19 == 9):
                        non_mas_teams.add(tm_cand)
                for tm_cand in stnd['Team_Name'].unique():
                    if tm_cand not in mas_teams and tm_cand not in non_mas_teams:
                        if len(mas_teams) < 6:
                            mas_teams.add(tm_cand)
                        else:
                            non_mas_teams.add(tm_cand)
                div_groups = [
                    ("M.A.S.", sorted(list(mas_teams))),
                    ("Non-M.A.S.", sorted(list(non_mas_teams)))
                ]

        if stnd_tab_mode in ["Standings & Playoff Odds", "Standings Only"]:
            if has_divisions and stnd_view_mode == "Division View" and div_groups:
                for div_name, div_members in div_groups:
                    st.markdown(f"#### {div_name}")
                    sub_div = stnd[stnd['Team_Name'].isin(div_members)].copy().sort_values(['Win_Pct_Raw', 'PF_Raw'], ascending=[False, False]).reset_index(drop=True)
                    sub_div['Rank'] = (sub_div.index + 1).map(lambda x: f"{x}{'th' if 11 <= x % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(x % 10, 'th')}")
                    render_html_table(sub_div[cols_disp].rename(columns={'Team_Name': 'Team'}), highlight_fn=hl_stnd)
            else:
                render_html_table(stnd[cols_disp].rename(columns={'Team_Name': 'Team'}), highlight_fn=hl_stnd)

        if stnd_tab_mode in ["Standings & Playoff Odds", "Playoff Odds & Moneylines Only"]:
            import odds_engine

            st.markdown(f"### Playoff Odds & Moneyline Board (Through Week {sel_wk})")
            szn_records = szn_data[['Week_Num', 'Team_Name', 'Opponent_Team_Name', 'Actual_Points', 'Opp_Points', 'W', 'L', 'T']].to_dict('records')
            odds_df, odds_meta = odds_engine.run_playoff_odds_simulation_cached(
                szn_str_clean,
                int(sel_wk),
                szn_records,
                div_groups=div_groups if has_divisions else None,
                n_wl_scenarios=5000,
                n_score_passes=10
            )
            if not odds_df.empty:
                rem_w = odds_meta.get('rem_weeks', 0)
                rem_g = odds_meta.get('rem_games', 0)
                if rem_g > 0:
                    st.caption(
                        f"**Simulation Engine:** `5,000` 50/50 W-L schedule permutations × `10` independent 3-regime scoring passes (`{odds_meta['total_runs']:,}` total runs) "
                        f"across `{rem_g}` remaining regular-season games (`{rem_w}` weeks left). "
                        f"Scoring regimes draw from Season Range (`{odds_meta['szn_min']:.1f}–{odds_meta['szn_max']:.1f}`), "
                        f"League Avg ± 2σ (`{odds_meta['lg_mean']:.1f} ± {2*odds_meta['lg_sd']:.1f}`), and Team Avg ± 2σ. "
                        f"`*` = Mathematically Clinched / Eliminated; `>99.9%` (`-100000`) / `<0.1%` (`+100000`) = 100% or 0% in sims but still mathematically live."
                    )
                else:
                    st.caption("Regular season complete — all playoff seeds and outcomes are locked.")

                disp_odds_cols = [
                    'Rank', 'Team', 'Current Record', 'Current PF', 'Avg Seed',
                    'Playoff %', 'Playoff ML', 'First-Round Bye %', 'Bye ML', 'Last Place Game %', 'Last Place Game ML'
                ]
                def _hl_odds(row):
                    styles = []
                    po_val = str(row.get('Playoff ML', ''))
                    for c in row.index:
                        if c in ('Playoff %', 'Playoff ML') and po_val == 'CLINCHED':
                            styles.append('background-color: #dcfce7; color: #166534; font-weight: 700;')
                        elif c in ('Playoff %', 'Playoff ML') and po_val == 'ELIM':
                            styles.append('background-color: #fee2e2; color: #991b1b;')
                        elif c in ('Playoff ML', 'Bye ML', 'Last Place Game ML'):
                            styles.append('font-family: monospace; font-weight: 600;')
                        else:
                            styles.append('')
                    return styles

                render_html_table(odds_df[disp_odds_cols], highlight_fn=_hl_odds)
    else:
        st.write("No regular season data found.")

elif active_tab == "Records":
    rec_categories = {
        "Single-Game Scoring": [
            "Highest Scoring Weeks",
            "Lowest Scoring Weeks",
            "Highest Scoring Losses",
            "Lowest Scoring Wins",
            "Lowest Scoring Weekly Bags",
            "Most Points On/Before Thanksgiving"
        ],
        "Swings & Heartbreaks": [
            "Biggest Blowouts",
            "Closest Games",
            "Largest Monday Night Comebacks",
            "Negative Starter Heartbreaks",
            "Managerial Regret (Bench Heartbreaks)",
            "Kicker Margin Games",
            "Biggest Positional Discrepancies (QB, D/ST, K)"
        ],
        "Season Records": [
            "Most Points Per Game in a Season",
            "Least Points Per Game in a Season",
            "Most & Least PPG in a Season by Position",
            "Best & Worst Avg Weekly PF & PA Rank",
            "Best & Worst Season Winning Percentage",
            "Longest Win Streak",
            "Longest Losing Streak",
            "Most Consecutive 100+ Point Games",
            "Weekly Bag & Last Place Streaks",
            "Top / Bottom N Weekly Scoring Streaks",
            "Playoff Odds Comebacks & Collapses",
            "Highest Season Luck Factor",
            "Lowest Season Luck Factor"
        ],
        "Franchise Records": [
            "All-Time Records",
            "Team Record - Highest Score",
            "Team Record - Lowest Score",
            "Weekly Bag by Team",
            "Weekly Last Place Score by Team",
            "Longest Head-to-Head Streaks"
        ],
        "Player & Lineup Records": [
            "Single-Game Player Records",
            "QB + Pass Catcher Stacks",
            "Single-Team Lineup Highs",
            "Situational Lineup Records",
            "Roster & Starter Milestones",
            "Age Records (Players & Lineups)"
        ],
        "League-Wide & Matrices": [
            "League-Wide Weekly Scoring Records",
            "Positional Scoring by Team (Season / All-Time)",
            "Weekly Scoring Rank Heatmap",
            "Most & Least Used NFL Teams by Manager",
            "NFL Franchise Usage Matrix (12 Teams x 32 NFL Teams)",
            "Head-to-Head Record Matrix"
        ]
    }
    if 'Top_2_Game' in games.columns:
        rec_categories["Single-Game Scoring"].append("Top 2 Matchups")
    if 'Bottom_2_Game' in games.columns:
        rec_categories["Single-Game Scoring"].append("Bottom 2 Matchups")

    sel_grp = st.radio("Record Category:", list(rec_categories.keys()), horizontal=True, key="rec_cat_group")
    rec_type = st.radio("Select Record:", rec_categories[sel_grp], horizontal=True, key="rec_sub_type")
    st.write("---")

    bag_szns = sorted([str(s).replace('.0','').strip() for s in games['Season'].unique() if str(s).replace('.0','').strip().isdigit() and int(str(s).replace('.0','').strip()) >= 2019], key=lambda x: int(x))
    lp_szns = sorted([str(s).replace('.0','').strip() for s in games['Season'].unique() if str(s).replace('.0','').strip().isdigit() and int(str(s).replace('.0','').strip()) >= 2017], key=lambda x: int(x))

    rs_map = {(str(r['Season']).replace('.0','').strip(), str(r['Team_Name']).strip()): format_ordinal(r['RS_Rank']) for _, r in rs_ranks_df.iterrows()} if not rs_ranks_df.empty and 'Team_Name' in rs_ranks_df.columns else {}
    po_all = games[games['Game_Type'] == 2]
    po_map = {(str(s).replace('.0','').strip(), str(t).strip()): get_playoff_outcome(grp) for (s, t), grp in po_all.groupby(['Season', 'Team_Name'])} if not po_all.empty else {}

    all_reg = games[games['Game_Type'] == 1].copy()
    if not all_reg.empty:
        all_reg['Season_Str'] = all_reg['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        all_reg['Weekly_Rank'] = all_reg.groupby(['Season_Str', 'Week_Num'])['Actual_Points'].rank(ascending=False, method='average')
        all_reg['Weekly_PA_Rank'] = all_reg.groupby(['Season_Str', 'Week_Num'])['Opp_Points'].rank(ascending=False, method='average')
        all_reg['N_Teams'] = all_reg.groupby(['Season_Str', 'Week_Num'])['Team_Name'].transform('count')
        all_reg['Exp_Win'] = all_reg.apply(lambda r: (r['N_Teams'] - r['Weekly_Rank']) / (r['N_Teams'] - 1) if r['N_Teams'] > 1 else 0.0, axis=1)

        s_agg = all_reg.groupby(['Season_Str', 'Team_Name']).agg(
            W=('W', 'sum'),
            L=('L', 'sum'),
            T=('T', 'sum'),
            PF=('Actual_Points', 'sum'),
            PA=('Opp_Points', 'sum'),
            Exp_Win_Total=('Exp_Win', 'sum'),
            Avg_Wk_PF_Rk_Num=('Weekly_Rank', 'mean'),
            Avg_Wk_PA_Rk_Num=('Weekly_PA_Rank', 'mean'),
            Games_Count=('W', 'count')
        ).reset_index()
        s_agg['Record'] = s_agg.apply(lambda r: f"{int(r['W'])}-{int(r['L'])}" + (f"-{int(r['T'])}" if r['T']>0 else ""), axis=1)
        s_agg['Luck_Num'] = s_agg['W'] - s_agg['Exp_Win_Total']
        s_agg['Expected Wins'] = s_agg['Exp_Win_Total'].apply(lambda x: f"{float(x):.1f}")
        s_agg['Luck Factor'] = s_agg['Luck_Num'].apply(lambda x: "0.0" if abs(x)<0.05 else f"{x:+.1f}")
        s_agg['PF_Formatted'] = s_agg['PF'].apply(lambda x: f"{float(x):.1f}")
        s_agg['PPG_Num'] = s_agg['PF'] / s_agg['Games_Count']
        s_agg['PF/G'] = s_agg['PPG_Num'].apply(lambda x: f"{float(x):.1f}")
        s_agg['PAG_Num'] = s_agg['PA'] / s_agg['Games_Count']
        s_agg['PA/G'] = s_agg['PAG_Num'].apply(lambda x: f"{float(x):.1f}")
        s_agg['Avg Wk PF Rk'] = s_agg['Avg_Wk_PF_Rk_Num'].apply(lambda x: f"{float(x):.2f}")
        s_agg['Avg Wk PA Rk'] = s_agg['Avg_Wk_PA_Rk_Num'].apply(lambda x: f"{float(x):.2f}")
        s_agg['Regular Season Finish'] = s_agg.apply(lambda r: rs_map.get((str(r['Season_Str']).strip(), str(r['Team_Name']).strip()), ""), axis=1)
        s_agg['Playoff Outcome'] = s_agg.apply(lambda r: po_map.get((str(r['Season_Str']).strip(), str(r['Team_Name']).strip()), ""), axis=1)
        s_agg = s_agg.rename(columns={'Season_Str': 'Season', 'Team_Name': 'Team'})
    else:
        s_agg = pd.DataFrame()

    s_comp = s_agg[s_agg['Season'].isin(completed_playoff_seasons)].copy() if not s_agg.empty else pd.DataFrame()

    if rec_type == "All-Time Records":
        st.write("### All-Time Records")
        st.write("Regular season win-loss records by season. Green indicates a playoff berth, and bold with a trophy (🏆) indicates the league champion.")

        all_szns = sorted([str(s).replace('.0', '').strip() for s in games['Season'].dropna().unique() if str(s).replace('.0', '').strip().isdigit()], key=lambda x: int(x))

        po_games = games[games['Game_Type'] == 2]
        po_teams_by_szn = {}
        for s, grp in po_games.groupby('Season'):
            s_str = str(s).replace('.0', '').strip()
            po_teams_by_szn[s_str] = set(grp['Team_Name'].dropna().unique())

        finals_games = games[
            (games['Game_Type'] == 2) &
            (games['Playoff_Round'].astype(str).str.strip().str.lower().isin(['finals', 'championship'])) &
            (games['W'] == 1)
        ]
        champ_by_szn = dict(zip(
            finals_games['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip(),
            finals_games['Team_Name'].astype(str).str.strip()
        ))

        reg_data = games[(games['Game_Type'] == 1) & (games['Team_Name'].str.upper() != 'CAM')].copy()
        reg_data['Season_Str'] = reg_data['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        reg_data['Team_Str'] = reg_data['Team_Name'].astype(str).str.strip()

        reg_counts = reg_data.groupby(['Team_Str', 'Season_Str']).agg(
            W=('W', 'sum'),
            L=('L', 'sum'),
            T=('T', 'sum')
        ).reset_index()

        table_rows = []
        for tm in teams_no_cam:
            row_data = {'Team': tm, 'tot_w': 0, 'tot_l': 0, 'tot_t': 0, 'cells': {}}
            for s in all_szns:
                sub = reg_counts[(reg_counts['Team_Str'] == tm) & (reg_counts['Season_Str'] == s)]
                if not sub.empty:
                    w = int(sub.iloc[0]['W'])
                    l = int(sub.iloc[0]['L'])
                    t = int(sub.iloc[0]['T'])
                    row_data['tot_w'] += w
                    row_data['tot_l'] += l
                    row_data['tot_t'] += t
                    rec_str = f"{w} - {l}" if t == 0 else f"{w} - {l} - {t}"
                    is_champ = (champ_by_szn.get(s) == tm)
                    is_po = (tm in po_teams_by_szn.get(s, set()))
                    row_data['cells'][s] = {
                        'text': rec_str,
                        'is_po': is_po,
                        'is_champ': is_champ,
                        'is_na': False
                    }
                else:
                    row_data['cells'][s] = {
                        'text': 'n/a',
                        'is_po': False,
                        'is_champ': False,
                        'is_na': True
                    }
            gp = row_data['tot_w'] + row_data['tot_l'] + row_data['tot_t']
            row_data['win_pct'] = (row_data['tot_w'] / gp) if gp > 0 else 0.0
            row_data['all_time_str'] = f"{row_data['tot_w']} - {row_data['tot_l']}" if row_data['tot_t'] == 0 else f"{row_data['tot_w']} - {row_data['tot_l']} - {row_data['tot_t']}"
            row_data['pct_str'] = f"{row_data['win_pct']:.3f}".replace("0.", ".", 1) if row_data['win_pct'] < 1 else f"{row_data['win_pct']:.3f}"
            table_rows.append(row_data)

        table_rows = sorted(table_rows, key=lambda x: (x['win_pct'], x['tot_w']), reverse=True)

        th_style = "border: 1px solid #111; padding: 6px 10px; font-weight: 700; background-color: #f8f9fa;"
        header_html = f'<tr><th style="{th_style} text-align: left;">Manager</th>'
        for s in all_szns:
            header_html += f'<th style="{th_style}">{s}</th>'
        header_html += f'<th style="{th_style} border-left: 2px solid #111;">All-Time</th>'
        header_html += f'<th style="{th_style}">Win %</th></tr>'

        body_html = ""
        for r in table_rows:
            body_html += f'<tr><td style="border: 1px solid #111; padding: 6px 12px; font-weight: 600; text-align: left; background-color: #ffffff;">{r["Team"]}</td>'
            for s in all_szns:
                cell = r['cells'][s]
                if cell['is_na']:
                    bg = "#bfbfbf"
                    txt = '<span style="font-style: italic; color: #444;">n/a</span>'
                elif cell['is_champ']:
                    bg = "#d9ead3"
                    txt = f'🏆 <b>{cell["text"]}</b>'
                elif cell['is_po']:
                    bg = "#d9ead3"
                    txt = cell['text']
                else:
                    bg = "#ffffff"
                    txt = cell['text']
                body_html += f'<td style="border: 1px solid #111; padding: 6px 10px; background-color: {bg}; white-space: nowrap;">{txt}</td>'

            body_html += f'<td style="border: 1px solid #111; border-left: 2px solid #111; padding: 6px 12px; font-weight: 600; background-color: #ffffff; white-space: nowrap;">{r["all_time_str"]}</td>'
            body_html += f'<td style="border: 1px solid #111; padding: 6px 12px; background-color: #ffffff;">{r["pct_str"]}</td></tr>'

        full_table = f'<table style="width: 100%; border-collapse: collapse; text-align: center; font-size: 14px; margin-top: 10px; border: 2px solid #111;"><thead>{header_html}</thead><tbody>{body_html}</tbody></table>'
        st.markdown(full_table, unsafe_allow_html=True)

    elif rec_type == "Highest Scoring Weeks":
        df = games[games['Game_Type'].isin([1, 2])].copy()
        df['Points_Num'] = pd.to_numeric(df['Actual_Points'], errors='coerce')
        df = df.sort_values(['Points_Num', 'Season_Num', 'Week_Num'], ascending=[False, False, False]).reset_index(drop=True)
        df = slice_top_n_with_ties(df, 'Points_Num', 15, round_digits=1)
        df = apply_competition_rank(df, 'Points_Num', round_digits=1)
        df['Points'] = df.apply(lambda r: make_box_link(f"{float(r['Points_Num']):.1f}", r['Season'], r['Week'], r['Team_Name']), axis=1)
        df['Opponent Score'] = pd.to_numeric(df['Opp_Points'], errors='coerce').apply(lambda x: f"{float(x):.1f}" if pd.notna(x) else "-")
        df['Result'] = df.apply(lambda r: "W" if r.get('W') == 1 else ("L" if r.get('L') == 1 else "T"), axis=1)
        render_html_table(df[['Rank', 'Season', 'Week', 'Team_Name', 'Points', 'Opponent_Team_Name', 'Opponent Score', 'Result']].rename(columns={'Team_Name': 'Team', 'Opponent_Team_Name': 'Opponent'}))

    elif rec_type == "Lowest Scoring Weeks":
        df = games[(games['Actual_Points'] > 0) & (games['Game_Type'].isin([1, 2]))].copy()
        df['Points_Num'] = pd.to_numeric(df['Actual_Points'], errors='coerce')
        df = df.sort_values(['Points_Num', 'Season_Num', 'Week_Num'], ascending=[True, False, False]).reset_index(drop=True)
        df = slice_top_n_with_ties(df, 'Points_Num', 15, round_digits=1)
        df = apply_competition_rank(df, 'Points_Num', round_digits=1)
        df['Points'] = df.apply(lambda r: make_box_link(f"{float(r['Points_Num']):.1f}", r['Season'], r['Week'], r['Team_Name']), axis=1)
        df['Opponent Score'] = pd.to_numeric(df['Opp_Points'], errors='coerce').apply(lambda x: f"{float(x):.1f}" if pd.notna(x) else "-")
        df['Result'] = df.apply(lambda r: "W" if r.get('W') == 1 else ("L" if r.get('L') == 1 else "T"), axis=1)
        render_html_table(df[['Rank', 'Season', 'Week', 'Team_Name', 'Points', 'Opponent_Team_Name', 'Opponent Score', 'Result']].rename(columns={'Team_Name': 'Team', 'Opponent_Team_Name': 'Opponent'}))

    elif rec_type == "Highest Scoring Losses":
        df = games[(games['L'] == 1) & (games['Game_Type'].isin([1, 2]))].copy()
        df['Points_Num'] = pd.to_numeric(df['Actual_Points'], errors='coerce')
        df = df.sort_values(['Points_Num', 'Season_Num', 'Week_Num'], ascending=[False, False, False]).reset_index(drop=True)
        df = slice_top_n_with_ties(df, 'Points_Num', 15, round_digits=1)
        df = apply_competition_rank(df, 'Points_Num', round_digits=1)
        df['Loser Pts'] = df.apply(lambda r: make_box_link(f"{float(r['Points_Num']):.1f}", r['Season'], r['Week'], r['Team_Name']), axis=1)
        df['Winner Pts'] = df.apply(lambda r: make_box_link(f"{float(r['Opp_Points']):.1f}", r['Season'], r['Week'], r['Opponent_Team_Name']), axis=1)
        df['Margin'] = df['Margin'].apply(lambda x: f"{float(x):.1f}")
        render_html_table(df[['Rank', 'Season', 'Week', 'Team_Name', 'Loser Pts', 'Opponent_Team_Name', 'Winner Pts', 'Margin']].rename(columns={'Team_Name': 'Loser', 'Opponent_Team_Name': 'Winner'}))

    elif rec_type == "Lowest Scoring Wins":
        df = games[(games['W'] == 1) & (games['Actual_Points'] > 0) & (games['Game_Type'].isin([1, 2]))].copy()
        df['Points_Num'] = pd.to_numeric(df['Actual_Points'], errors='coerce')
        df = df.sort_values(['Points_Num', 'Season_Num', 'Week_Num'], ascending=[True, False, False]).reset_index(drop=True)
        df = slice_top_n_with_ties(df, 'Points_Num', 15, round_digits=1)
        df = apply_competition_rank(df, 'Points_Num', round_digits=1)
        df['Winner Pts'] = df.apply(lambda r: make_box_link(f"{float(r['Points_Num']):.1f}", r['Season'], r['Week'], r['Team_Name']), axis=1)
        df['Loser Pts'] = df.apply(lambda r: make_box_link(f"{float(r['Opp_Points']):.1f}", r['Season'], r['Week'], r['Opponent_Team_Name']), axis=1)
        df['Margin'] = df['Margin'].apply(lambda x: f"{float(x):.1f}")
        render_html_table(df[['Rank', 'Season', 'Week', 'Team_Name', 'Winner Pts', 'Opponent_Team_Name', 'Loser Pts', 'Margin']].rename(columns={'Team_Name': 'Winner', 'Opponent_Team_Name': 'Loser'}))

    elif rec_type == "Most Points On/Before Thanksgiving":
        st.markdown("### Most Points Scored On or Before Thanksgiving Day")
        st.caption(
            "Total starter points scored from games played on or before Thanksgiving Day (including Wednesday-before-Thanksgiving games starting in 2026). "
            "Requires Box Score game-date data (2019–present)."
        )
        if box_df.empty or 'Game_Date' not in box_df.columns:
            st.info("Box score game-date data is not available.")
        else:
            from datetime import date, timedelta
            _tb = box_df.copy()
            _slot_c = 'Slot' if 'Slot' in _tb.columns else None
            if _slot_c:
                _tb = _tb[~_tb[_slot_c].astype(str).str.upper().str.strip().isin(['BE', 'IR', 'BENCH', 'TAXI'])].copy()
            _tb['Season_Int'] = pd.to_numeric(_tb['Season'], errors='coerce').fillna(0).astype(int)
            _tb['Week_Int'] = pd.to_numeric(_tb['Week'], errors='coerce').fillna(0).astype(int)
            _tb['Pts_Num'] = pd.to_numeric(_tb['Actual_Points'], errors='coerce').fillna(0.0)
            _tb['G_Date'] = pd.to_datetime(_tb['Game_Date'], errors='coerce').dt.date
            _tb = _tb.dropna(subset=['G_Date']).copy()
            _tb = _tb[_tb['Season_Int'] >= 2019].copy()

            def _tgiving_date(yr):
                nov1 = date(int(yr), 11, 1)
                first_thu = 1 + (3 - nov1.weekday()) % 7
                return date(int(yr), 11, first_thu + 21)

            _tg_map = {yr: _tgiving_date(yr) for yr in _tb['Season_Int'].unique()}
            # Match games played in the Thanksgiving week window: Mon/Tue/Wed/Thu ending on Thanksgiving Day
            _tb['TG_Date'] = _tb['Season_Int'].map(_tg_map)
            _tb['Days_Before_TG'] = (_tb['TG_Date'] - _tb['G_Date']).apply(lambda d: d.days)
            _tg_hits = _tb[(_tb['Days_Before_TG'] >= 0) & (_tb['Days_Before_TG'] <= 3)].copy()

            if _tg_hits.empty:
                st.info("No Thanksgiving-day or pre-Thanksgiving starter performances found.")
            else:
                # Build lookup of final matchup result & score from games
                _gm_lkp = {}
                for _, _gr in games.iterrows():
                    _gs = str(_gr['Season']).replace('.0', '').strip()
                    _gw = int(pd.to_numeric(_gr['Week_Num'], errors='coerce') or 0)
                    _gt = str(_gr['Team_Name']).strip()
                    _go = str(_gr['Opponent_Team_Name']).strip()
                    _res = 'W' if _gr['W'] else ('L' if _gr['L'] else 'T')
                    _gm_lkp[(_gs, _gw, _gt)] = (float(_gr['Actual_Points']), float(_gr['Opp_Points']), _go, _res)

                _tg_rows = []
                for (_yr, _wk, _tm), _grp in _tg_hits.groupby(['Season_Int', 'Week_Int', 'Team_Name']):
                    _tm_s = str(_tm).strip()
                    if _tm_s.upper() == 'CAM':
                        continue
                    _pts_sum = float(_grp['Pts_Num'].sum())
                    _grp_s = _grp.sort_values('Pts_Num', ascending=False)
                    _p_col = 'Player_Name' if 'Player_Name' in _grp_s.columns else 'Player'
                    _pos_col = 'Position' if 'Position' in _grp_s.columns else 'Pos'
                    _brk = ", ".join([
                        f"{r[_p_col]} ({r[_pos_col]}, {float(r['Pts_Num']):.1f})"
                        for _, r in _grp_s.iterrows()
                    ])
                    _gi = _gm_lkp.get((str(_yr), int(_wk), _tm_s))
                    _fin_str = f"{_gi[0]:.1f} - {_gi[1]:.1f}" if _gi else "-"
                    _opp_str = _gi[2] if _gi else "-"
                    _out_str = _gi[3] if _gi else "-"
                    _tg_rows.append({
                        'Season': str(_yr),
                        'Week': int(_wk),
                        'Team': _tm_s,
                        'TG_Num': _pts_sum,
                        'Starters': len(_grp_s),
                        'Pts by Thanksgiving': make_box_link(f"{_pts_sum:.1f}", str(_yr), int(_wk), _tm_s),
                        'Final Score': _fin_str,
                        'Opponent': _opp_str,
                        'Outcome': _out_str,
                        'Thanksgiving Starters': _brk,
                    })

                if _tg_rows:
                    _tg_df = pd.DataFrame(_tg_rows).sort_values(['TG_Num', 'Season'], ascending=[False, False]).reset_index(drop=True)
                    _tg_df = slice_top_n_with_ties(_tg_df, 'TG_Num', 25, round_digits=1)
                    _tg_df = apply_competition_rank(_tg_df, 'TG_Num', round_digits=1)
                    render_html_table(
                        _tg_df[['Rank', 'Season', 'Week', 'Team', 'Starters', 'Pts by Thanksgiving', 'Final Score', 'Opponent', 'Outcome', 'Thanksgiving Starters']],
                        left_align_cols=['Thanksgiving Starters']
                    )

    elif rec_type == "Head-to-Head Record Matrix":
        st.markdown("### All-Time Head-to-Head Record Matrix")
        _h2h_scope = st.radio(
            "Game Scope:",
            ["Regular Season + Playoffs", "Regular Season Only", "Playoffs Only"],
            horizontal=True,
            key="rec_h2h_mat_scope"
        )
        if _h2h_scope == "Regular Season Only":
            _hm_df = games[games['Game_Type'] == 1].copy()
        elif _h2h_scope == "Playoffs Only":
            _hm_df = games[games['Game_Type'] == 2].copy()
        else:
            _hm_df = games[games['Game_Type'].isin([1, 2])].copy()

        _hm_df['T1'] = _hm_df['Team_Name'].astype(str).str.strip()
        _hm_df['T2'] = _hm_df['Opponent_Team_Name'].astype(str).str.strip()
        _hm_df = _hm_df[(_hm_df['T1'].str.upper() != 'CAM') & (_hm_df['T2'].str.upper() != 'CAM') & (_hm_df['T2'].str.upper() != 'BYE')].copy()

        _mgrs = sorted([m for m in teams if str(m).strip().upper() != 'CAM'])
        _pair_wl = {}
        for (_a, _b), _g in _hm_df.groupby(['T1', 'T2']):
            _pair_wl[(_a, _b)] = (int(_g['W'].sum()), int(_g['L'].sum()), int(_g['T'].sum()))

        _th_s = "padding: 6px 8px; background: #f8fafc; border-bottom: 2px solid #cbd5e1; font-size: 12px; font-weight: 700; text-align: center; color: #0f172a;"
        _html_m = [
            '<div style="overflow-x:auto; border:1px solid #e2e8f0; border-radius:8px; background:#fff; margin-top:8px;">',
            '<table style="width:100%; border-collapse:collapse; font-size:12.5px; white-space:nowrap;">',
            '<thead><tr>' + f'<th style="{_th_s} text-align:left; position:sticky; left:0; z-index:2; border-right:2px solid #cbd5e1;">Opponent</th>' +
            ''.join([f'<th style="{_th_s}">{m}</th>' for m in _mgrs]) + '</tr></thead><tbody>'
        ]
        for _r_m in _mgrs:
            _row_cells = [f'<td style="padding:6px 10px; font-weight:700; background:#f8fafc; border-bottom:1px solid #f1f5f9; border-right:2px solid #cbd5e1; position:sticky; left:0; z-index:1;">{_r_m}</td>']
            for _c_m in _mgrs:
                if _r_m == _c_m:
                    _row_cells.append('<td style="padding:6px 8px; background:#000000; border-bottom:1px solid #1e293b;"></td>')
                else:
                    _w, _l, _t = _pair_wl.get((_c_m, _r_m), (0, 0, 0))
                    if _w + _l + _t == 0:
                        _row_cells.append('<td style="padding:6px 8px; text-align:center; color:#94a3b8; border-bottom:1px solid #f1f5f9;">0-0</td>')
                    else:
                        _rec = f"{_w}-{_l}" + (f"-{_t}" if _t > 0 else "")
                        if _w > _l:
                            _bg, _fg, _fw = "#dcfce7", "#166534", "700"
                        elif _l > _w:
                            _bg, _fg, _fw = "#fee2e2", "#991b1b", "600"
                        else:
                            _bg, _fg, _fw = "#f8fafc", "#334155", "600"
                        _row_cells.append(f'<td style="padding:6px 8px; text-align:center; background:{_bg}; color:{_fg}; font-weight:{_fw}; border-bottom:1px solid #f1f5f9;">{_rec}</td>')
            _html_m.append('<tr>' + ''.join(_row_cells) + '</tr>')
        _html_m.append('</tbody></table></div>')
        st.caption("Read down each column: Column = Manager, Row = Opponent (green = winning series, red = losing series).")
        st.markdown("".join(_html_m), unsafe_allow_html=True)

    elif rec_type == "Lowest Scoring Weekly Bags":
        df = games[games['Is_High_Scorer']].copy()
        if not df.empty:
            df['Points_Num'] = pd.to_numeric(df['Actual_Points'], errors='coerce')
            df = df.sort_values(['Points_Num', 'Season_Num', 'Week_Num'], ascending=[True, False, False]).reset_index(drop=True)
            df = slice_top_n_with_ties(df, 'Points_Num', 15, round_digits=1)
            df = apply_competition_rank(df, 'Points_Num', round_digits=1)
            df['Points'] = df.apply(lambda r: make_box_link(f"{float(r['Points_Num']):.1f}", r['Season'], r['Week'], r['Team_Name']), axis=1)
            render_html_table(df[['Rank', 'Season', 'Week', 'Team_Name', 'Points', 'Opponent_Team_Name']].rename(columns={'Team_Name': 'Team', 'Opponent_Team_Name': 'Opponent'}))

    elif rec_type == "Largest Monday Night Comebacks":
        df = get_monday_comebacks(box_df, games)
        if not df.empty:
            df = apply_competition_rank(df, 'Deficit_Num', round_digits=1)
            cols = ['Rank', 'Deficit Overcome', 'Final Score', 'Winner', 'Loser', 'Season', 'Week', 'Winning Team Monday Players', 'Losing Team Monday Players']
            render_html_table(df[cols], left_align_cols=['Winning Team Monday Players', 'Losing Team Monday Players'])
        else:
            st.info("No Monday night comebacks found.")

    elif rec_type == "Biggest Blowouts":
        df = games[(games['W'] == 1) & (games['Game_Type'].isin([1, 2]))].copy()
        df['Margin_Num'] = pd.to_numeric(df['Margin'], errors='coerce')
        df = df.sort_values(['Margin_Num', 'Season_Num', 'Week_Num'], ascending=[False, False, False]).reset_index(drop=True)
        df = slice_top_n_with_ties(df, 'Margin_Num', 15, round_digits=1)
        df = apply_competition_rank(df, 'Margin_Num', round_digits=1)
        df['Winner Pts'] = df['Actual_Points'].apply(lambda x: f"{float(x):.1f}")
        df['Loser Pts'] = df['Opp_Points'].apply(lambda x: f"{float(x):.1f}")
        df['Margin_Disp'] = df['Margin_Num'].apply(lambda x: f"{float(x):.1f}")
        render_html_table(df[['Rank', 'Season', 'Week', 'Team_Name', 'Winner Pts', 'Opponent_Team_Name', 'Loser Pts', 'Margin_Disp']].rename(columns={'Team_Name': 'Winner', 'Opponent_Team_Name': 'Loser', 'Margin_Disp': 'Margin'}))

    elif rec_type == "Closest Games":
        df = games[(games['W'] == 1) & (games['Margin'] > 0) & (games['Margin'] <= 1.00) & (games['Game_Type'].isin([1, 2]))].copy()
        if not df.empty:
            df['Margin_Num'] = pd.to_numeric(df['Margin'], errors='coerce')
            df = df.sort_values(['Margin_Num', 'Season_Num', 'Week_Num'], ascending=[True, False, False]).reset_index(drop=True)
            df = apply_competition_rank(df, 'Margin_Num', round_digits=2)
            df['Winner Pts'] = df['Actual_Points'].apply(lambda x: f"{float(x):.2f}")
            df['Loser Pts'] = df['Opp_Points'].apply(lambda x: f"{float(x):.2f}")
            df['Margin_Disp'] = df['Margin_Num'].apply(lambda x: f"{float(x):.2f}")
            render_html_table(df[['Rank', 'Season', 'Week', 'Team_Name', 'Winner Pts', 'Opponent_Team_Name', 'Loser Pts', 'Margin_Disp']].rename(columns={'Team_Name': 'Winner', 'Opponent_Team_Name': 'Loser', 'Margin_Disp': 'Margin'}))
        else:
            st.info("No games decided by 1.00 point or less.")

    elif rec_type == "Top 2 Matchups":
        if 'Top_2_Game' in games.columns:
            top2_mask = games['Top_2_Game'].astype(str).str.strip().str.lower().isin(['1', '1.0', 'yes', 'true', 'y']) & (games['W'] == 1)
            top2 = games[top2_mask].sort_values(['Season_Num', 'Week_Num'], ascending=[False, False]).drop_duplicates(subset=['Season', 'Week']).copy()
            top2['Season'] = top2['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
            top2['Winner Pts'] = top2.apply(lambda r: make_box_link(f"{float(r['Actual_Points']):.1f}", r['Season'], r['Week'], r['Team_Name']), axis=1)
            top2['Loser Pts'] = top2.apply(lambda r: make_box_link(f"{float(r['Opp_Points']):.1f}", r['Season'], r['Week'], r['Opponent_Team_Name']), axis=1)
            top2['Margin'] = top2['Margin'].apply(lambda x: f"{float(x):.1f}")
            render_html_table(top2[['Season', 'Week', 'Team_Name', 'Winner Pts', 'Opponent_Team_Name', 'Loser Pts', 'Margin']].rename(columns={'Team_Name': 'Winner', 'Opponent_Team_Name': 'Loser'}))

    elif rec_type == "Bottom 2 Matchups":
        if 'Bottom_2_Game' in games.columns:
            bot2_mask = games['Bottom_2_Game'].astype(str).str.strip().str.lower().isin(['1', '1.0', 'yes', 'true', 'y']) & (games['W'] == 1)
            bot2 = games[bot2_mask].sort_values(['Season_Num', 'Week_Num'], ascending=[False, False]).drop_duplicates(subset=['Season', 'Week']).copy()
            bot2['Season'] = bot2['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
            bot2['Winner Pts'] = bot2.apply(lambda r: make_box_link(f"{float(r['Actual_Points']):.1f}", r['Season'], r['Week'], r['Team_Name']), axis=1)
            bot2['Loser Pts'] = bot2.apply(lambda r: make_box_link(f"{float(r['Opp_Points']):.1f}", r['Season'], r['Week'], r['Opponent_Team_Name']), axis=1)
            bot2['Margin'] = bot2['Margin'].apply(lambda x: f"{float(x):.1f}")
            render_html_table(bot2[['Season', 'Week', 'Team_Name', 'Winner Pts', 'Opponent_Team_Name', 'Loser Pts', 'Margin']].rename(columns={'Team_Name': 'Winner', 'Opponent_Team_Name': 'Loser'}))

    elif rec_type in [
        "Single-Game Player Records",
        "QB + Pass Catcher Stacks",
        "Single-Team Lineup Highs",
        "Situational Lineup Records",
        "Roster & Starter Milestones"
    ]:
        render_player_records_section(box_df, preselected_rec=rec_type)

    elif rec_type == "Most Points Per Game in a Season":
        if not s_agg.empty:
            top = s_agg.sort_values(['PPG_Num', 'Season'], ascending=[False, False]).reset_index(drop=True)
            top = slice_top_n_with_ties(top, 'PPG_Num', 15, round_digits=1)
            top = apply_competition_rank(top, 'PPG_Num', round_digits=1)
            top['Season_Display'] = top['Season'].apply(lambda s: str(s))
            render_html_table(
                top[['Rank', 'Season_Display', 'Team', 'Record', 'PF/G', 'PF_Formatted', 'Regular Season Finish', 'Playoff Outcome']].rename(columns={'Season_Display': 'Season', 'PF_Formatted': 'PF'}),
                highlight_fn=lambda r: ['font-style: italic; color: #1e3a8a;' if '*' in str(r.get('Season','')) else '' for _ in r.index]
            )
            if any(top['Season'] == '2026'):
                st.caption(r"\* *Active season*")

    elif rec_type == "Least Points Per Game in a Season":
        if not s_agg.empty:
            low = s_agg[s_agg['Season'] != '2017'].sort_values(['PPG_Num', 'Season'], ascending=[True, False]).reset_index(drop=True)
            low = slice_top_n_with_ties(low, 'PPG_Num', 20, round_digits=1)
            low = apply_competition_rank(low, 'PPG_Num', round_digits=1)
            low['Season_Display'] = low['Season'].apply(lambda s: str(s))
            render_html_table(
                low[['Rank', 'Season_Display', 'Team', 'Record', 'PF/G', 'PF_Formatted', 'Regular Season Finish', 'Playoff Outcome']].rename(columns={'Season_Display': 'Season', 'PF_Formatted': 'PF'}),
                highlight_fn=lambda r: ['font-style: italic; color: #1e3a8a;' if '*' in str(r.get('Season','')) else '' for _ in r.index]
            )
            if any(low['Season'] == '2026'):
                st.caption(r"\* *Active season*")

    elif rec_type == "Most & Least PPG in a Season by Position":
        st.write("### Most & Least PPG in a Season by Position (True Position Breakdown)")
        st.caption("Uses the exact true-position starter breakdown (`QB`, `RB`, `WR`, `TE`, `D/ST`, `K` — players started in `RB/WR/TE` Flex are credited to their true position). Toggle between **Points Per Game (PPG)** and **Points Per Starter** with visible starter counts to spot flex-heavy lineups.")
        if box_df.empty:
            st.info("Box score data not available.")
        else:
            cp1, cp2, cp3, cp4 = st.columns([0.9, 1.5, 1.1, 1.7])
            pos_rec_sel = cp1.selectbox("Position:", ["QB", "RB", "WR", "TE", "D/ST", "K"], key="pos_ppg_rec_pos")
            pos_rec_metric = cp2.radio("Metric:", ["Points Per Game (PPG)", "Points Per Starter"], horizontal=True, key="pos_ppg_rec_metric")
            pos_rec_dir = cp3.radio("Ranking:", ["Most", "Least"], horizontal=True, key="pos_ppg_rec_dir")
            pos_rec_scope = cp4.radio("Game Scope:", ["Regular Season Only", "Regular Season + Playoffs"], horizontal=True, key="pos_ppg_rec_scope")

            slot_c = 'Slot' if 'Slot' in box_df.columns else ('Lineup_Slot' if 'Lineup_Slot' in box_df.columns else 'Position')
            pts_c = 'Actual_Points' if 'Actual_Points' in box_df.columns else 'Points'
            pos_c = 'Position' if 'Position' in box_df.columns else ('Pos' if 'Pos' in box_df.columns else slot_c)

            b_pp = box_df.copy()
            b_pp['Season_Str'] = b_pp['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
            b_pp['Week_Num'] = pd.to_numeric(b_pp['Week'], errors='coerce').fillna(0).astype(int)
            b_pp['Team_Str'] = b_pp['Team_Name'].astype(str).str.strip()
            b_pp['Pts_Num'] = pd.to_numeric(b_pp[pts_c], errors='coerce').fillna(0.0)
            b_pp['Slot_Up'] = b_pp[slot_c].astype(str).str.strip().str.upper()

            def _map_tp_rec(r):
                p = str(r[pos_c]).strip().upper()
                s = str(r['Slot_Up']).strip().upper()
                if p in ['K', 'PK'] or s in ['K', 'PK']: return 'K'
                if p in ['D/ST', 'DST', 'DEF', 'DP'] or s in ['D/ST', 'DST', 'DEF']: return 'D/ST'
                if p in ['QB', 'RB', 'WR', 'TE']: return p
                if s in ['QB', 'RB', 'WR', 'TE']: return s
                return p

            b_pp['True_Pos'] = b_pp.apply(_map_tp_rec, axis=1)
            st_pp = b_pp[(~b_pp['Slot_Up'].isin(['BE', 'IR', 'BENCH', 'RES'])) & (b_pp['True_Pos'] == pos_rec_sel)].copy()
            del b_pp

            allowed_gt_pp = [1] if pos_rec_scope == "Regular Season Only" else [1, 2, 4]
            el_pp = games[games['Game_Type'].isin(allowed_gt_pp) & (games['Team_Name'].str.upper() != 'CAM')][['Season', 'Week', 'Team_Name']].drop_duplicates()
            el_pp['Season_Str'] = el_pp['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
            el_pp['Week_Num'] = pd.to_numeric(el_pp['Week'], errors='coerce').fillna(0).astype(int)
            el_pp['Team_Str'] = el_pp['Team_Name'].astype(str).str.strip()

            gp_szn_tm = el_pp.groupby(['Season_Str', 'Team_Str']).size().reset_index(name='Games')
            m_pp = pd.merge(st_pp, el_pp[['Season_Str', 'Week_Num', 'Team_Str']], on=['Season_Str', 'Week_Num', 'Team_Str'], how='inner')
            agg_szn_tm = m_pp.groupby(['Season_Str', 'Team_Str']).agg(
                Total_Pts=('Pts_Num', 'sum'),
                Starts=('Pts_Num', 'count')
            ).reset_index()

            res_pp = pd.merge(gp_szn_tm, agg_szn_tm, on=['Season_Str', 'Team_Str'], how='left')
            res_pp['Total_Pts'] = res_pp['Total_Pts'].fillna(0.0)
            res_pp['Starts'] = res_pp['Starts'].fillna(0).astype(int)
            res_pp = res_pp[res_pp['Games'] > 0].copy()
            if pos_rec_metric == "Points Per Starter":
                res_pp = res_pp[res_pp['Starts'] > 0].copy()
            res_pp['PPG_Num'] = res_pp['Total_Pts'] / res_pp['Games']
            res_pp['PPS_Num'] = res_pp.apply(lambda r: r['Total_Pts'] / r['Starts'] if r['Starts'] > 0 else 0.0, axis=1)

            rec_szn_map = {(str(r['Season']), str(r['Team'])): str(r['Record']) for _, r in s_agg.iterrows()} if not s_agg.empty else {}
            res_pp['Record'] = res_pp.apply(lambda r: rec_szn_map.get((r['Season_Str'], r['Team_Str']), ""), axis=1)
            res_pp['Regular Season Finish'] = res_pp.apply(lambda r: rs_map.get((r['Season_Str'], r['Team_Str']), ""), axis=1)
            res_pp['Playoff Outcome'] = res_pp.apply(lambda r: po_map.get((r['Season_Str'], r['Team_Str']), ""), axis=1)

            sort_col_pp = 'PPG_Num' if pos_rec_metric == "Points Per Game (PPG)" else 'PPS_Num'
            asc_pp = (pos_rec_dir == "Least")
            lim_pp = 20 if asc_pp else 15
            ranked_pp = res_pp.sort_values([sort_col_pp, 'Season_Str'], ascending=[asc_pp, False]).reset_index(drop=True)
            ranked_pp = slice_top_n_with_ties(ranked_pp, sort_col_pp, lim_pp, round_digits=1)
            ranked_pp = apply_competition_rank(ranked_pp, sort_col_pp, round_digits=1)
            ranked_pp['Season_Display'] = ranked_pp['Season_Str'].apply(lambda s: str(s))
            ranked_pp[f'{pos_rec_sel} PPG'] = ranked_pp['PPG_Num'].apply(lambda x: f"{float(x):.1f}")
            ranked_pp[f'{pos_rec_sel} Pts/Start'] = ranked_pp['PPS_Num'].apply(lambda x: f"{float(x):.1f}")
            ranked_pp[f'{pos_rec_sel} Total Pts'] = ranked_pp['Total_Pts'].apply(lambda x: f"{float(x):.1f}")

            metric_cols = (
                [f'{pos_rec_sel} PPG', f'{pos_rec_sel} Pts/Start', f'{pos_rec_sel} Total Pts']
                if pos_rec_metric == "Points Per Game (PPG)"
                else [f'{pos_rec_sel} Pts/Start', f'{pos_rec_sel} PPG', f'{pos_rec_sel} Total Pts']
            )
            render_html_table(
                ranked_pp[['Rank', 'Season_Display', 'Team_Str', 'Record', 'Games', 'Starts'] + metric_cols + ['Regular Season Finish', 'Playoff Outcome']].rename(
                    columns={'Season_Display': 'Season', 'Team_Str': 'Team', 'Starts': f'{pos_rec_sel} Starts'}
                ),
                highlight_fn=lambda r: ['font-style: italic; color: #1e3a8a;' if '*' in str(r.get('Season', '')) else '' for _ in r.index]
            )
            if any(ranked_pp['Season_Str'] == '2026'):
                st.caption(r"\* *Active season*")

    elif rec_type == "Longest Win Streak":
        w_df, _ = get_all_streaks_records(games)
        if not w_df.empty:
            df = w_df[w_df['Length'] >= 6].sort_values(['Length', 'Season'], ascending=[False, False]).reset_index(drop=True)
            if not df.empty:
                df = apply_competition_rank(df, 'Length', round_digits=0)
                df['Regular Season Finish'] = df.apply(lambda r: rs_map.get((str(r['Season']).strip(), str(r['Team']).strip()), ""), axis=1)
                df['Playoff Outcome'] = df.apply(lambda r: po_map.get((str(r['Season']).strip(), str(r['Team']).strip()), ""), axis=1)
                render_html_table(df[['Rank', 'Team', 'Season', 'Length', 'Span', 'Regular Season Finish', 'Playoff Outcome']].rename(columns={'Length': 'Streak'}))
            else:
                st.info("No win streaks of 6 or more games on record.")

    elif rec_type == "Longest Losing Streak":
        _, l_df = get_all_streaks_records(games)
        if not l_df.empty:
            df = l_df[l_df['Length'] >= 6].sort_values(['Length', 'Season'], ascending=[False, False]).reset_index(drop=True)
            if not df.empty:
                df = apply_competition_rank(df, 'Length', round_digits=0)
                df['Regular Season Finish'] = df.apply(lambda r: rs_map.get((str(r['Season']).strip(), str(r['Team']).strip()), ""), axis=1)
                df['Playoff Outcome'] = df.apply(lambda r: po_map.get((str(r['Season']).strip(), str(r['Team']).strip()), ""), axis=1)
                render_html_table(df[['Rank', 'Team', 'Season', 'Length', 'Span', 'Regular Season Finish', 'Playoff Outcome']].rename(columns={'Length': 'Streak'}))
            else:
                st.info("No losing streaks of 6 or more games on record.")

    elif rec_type == "Highest Season Luck Factor":
        if not s_agg.empty:
            df = s_agg[s_agg['Luck_Num'].round(1) >= 2.0].sort_values(['Luck_Num', 'Season'], ascending=[False, False]).reset_index(drop=True)
            if not df.empty:
                df = apply_competition_rank(df, 'Luck_Num', round_digits=1)
                has_26 = any(df['Season'].astype(str) == '2026')
                df['Season'] = df['Season'].apply(lambda s: str(s))
                render_html_table(df[['Rank', 'Season', 'Team', 'Record', 'Expected Wins', 'Luck Factor', 'Regular Season Finish', 'Playoff Outcome']])
            else:
                st.info("No seasons with a Luck Factor of +2.0 or higher.")

    elif rec_type == "Lowest Season Luck Factor":
        if not s_agg.empty:
            df = s_agg[s_agg['Luck_Num'].round(1) <= -2.0].sort_values(['Luck_Num', 'Season'], ascending=[True, False]).reset_index(drop=True)
            if not df.empty:
                df = apply_competition_rank(df, 'Luck_Num', round_digits=1)
                has_26 = any(df['Season'].astype(str) == '2026')
                df['Season'] = df['Season'].apply(lambda s: str(s))
                render_html_table(df[['Rank', 'Season', 'Team', 'Record', 'Expected Wins', 'Luck Factor', 'Regular Season Finish', 'Playoff Outcome']])
            else:
                st.info("No seasons with a Luck Factor of -2.0 or lower.")

    elif rec_type == "Best & Worst Season Winning Percentage":
        st.write("### Best & Worst Single-Season Winning Percentages")
        st.caption("Regular-season winning percentage (`(W + 0.5*T) / GP`), normalizing 13-game and 14-game eras. Filtered to seasons with **10+ wins** (Best) or **10+ losses** (Worst).")
        if not s_agg.empty:
            wp_dir = st.radio("Ranking:", ["Best Winning %", "Worst Winning %"], horizontal=True, key="rec_wp_dir")
            wp_df = s_agg.copy()
            wp_df['Win_Pct_Num'] = (wp_df['W'] + 0.5 * wp_df['T']) / wp_df['Games_Count']
            wp_df['Win %'] = wp_df['Win_Pct_Num'].apply(lambda x: f"{x:.3f}".replace("0.", ".", 1) if x < 1.0 else f"{x:.3f}")
            asc_wp = (wp_dir == "Worst Winning %")
            wp_df = wp_df[wp_df['L'] >= 10].copy() if asc_wp else wp_df[wp_df['W'] >= 10].copy()
            if not wp_df.empty:
                wp_df = wp_df.sort_values(['Win_Pct_Num', 'PPG_Num', 'Season'], ascending=[asc_wp, asc_wp, False]).reset_index(drop=True)
                wp_df = apply_competition_rank(wp_df, 'Win_Pct_Num', round_digits=4)
                has_26 = any(wp_df['Season'].astype(str) == '2026')
                wp_df['Season'] = wp_df['Season'].apply(lambda s: str(s))
                render_html_table(wp_df[['Rank', 'Season', 'Team', 'Record', 'Win %', 'PF/G', 'Regular Season Finish', 'Playoff Outcome']])
            else:
                st.info("No seasons meet the 10-win / 10-loss threshold.")
        else:
            st.info("No season records available.")

    elif rec_type == "Weekly Bag & Last Place Streaks":
        st.write("### Weekly Bag & Last Place Scorer Streaks (Single Season)")
        st.caption("Consecutive regular-season weeks finishing as the league's #1 scorer (Weekly Bag, 2019+) or #12 scorer (Weekly Last Place, 2017+). Streaks reset at the start of each season.")

        def _extract_szn_flag_streaks(df_in, flag_col):
            out = []
            if df_in.empty:
                return pd.DataFrame()
            for (szn_s, tm_n), grp in df_in.sort_values('Week_Num').groupby(['Season_Str', 'Team_Name']):
                curr = []
                prev_wk = None
                for _, r in grp.iterrows():
                    wk_i = int(r['Week_Num'])
                    pts_f = float(r['Actual_Points'])
                    if bool(r[flag_col]):
                        if curr and prev_wk is not None and wk_i == prev_wk + 1:
                            curr.append((wk_i, pts_f))
                        else:
                            if len(curr) >= 2:
                                out.append((szn_s, tm_n, curr))
                            curr = [(wk_i, pts_f)]
                    else:
                        if len(curr) >= 2:
                            out.append((szn_s, tm_n, curr))
                        curr = []
                    prev_wk = wk_i
                if len(curr) >= 2:
                    out.append((szn_s, tm_n, curr))
            rows = []
            for szn_s, tm_n, seq in out:
                wks_str = f"W{seq[0][0]} - W{seq[-1][0]}"
                scores_str = ", ".join(f"{p:.1f}" for _, p in seq)
                rows.append({
                    'Season': szn_s,
                    'Season_Sort': int(szn_s) if str(szn_s).isdigit() else 0,
                    'Start_Wk': int(seq[0][0]),
                    'Team': tm_n,
                    'Streak': len(seq),
                    'Weeks': wks_str,
                    'Weekly Scores': scores_str
                })
            return pd.DataFrame(rows)

        st.markdown("#### Longest Weekly Bag Streaks (2019+)")
        reg_bag_df = games[(games['Game_Type'] == 1) & (games['Season_Num'] >= 2019)].copy()
        reg_bag_df['Season_Str'] = reg_bag_df['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        bag_st_df = _extract_szn_flag_streaks(reg_bag_df, 'Is_High_Scorer')
        if not bag_st_df.empty:
            bag_st_df = bag_st_df.sort_values(['Streak', 'Season_Sort', 'Start_Wk'], ascending=[False, True, True]).reset_index(drop=True)
            bag_st_df = apply_competition_rank(bag_st_df, 'Streak', round_digits=0)
            render_html_table(
                bag_st_df[['Rank', 'Season', 'Team', 'Streak', 'Weeks', 'Weekly Scores']],
                highlight_fn=lambda r: ['font-style: italic; color: #1e3a8a;' if '*' in str(r.get('Season', '')) else '' for _ in r.index]
            )
        else:
            st.info("No 2+ week Weekly Bag streaks recorded since 2019.")

        st.markdown("#### Longest Weekly Last Place Scorer Streaks (2017+)")
        reg_lp_df = games[(games['Game_Type'] == 1) & (games['Season_Num'] >= 2017)].copy()
        reg_lp_df['Season_Str'] = reg_lp_df['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        reg_lp_df['Wk_Min_Pts'] = reg_lp_df.groupby(['Season_Str', 'Week_Num'])['Actual_Points'].transform('min')
        reg_lp_df['Is_Low_Scorer'] = (reg_lp_df['Actual_Points'] == reg_lp_df['Wk_Min_Pts'])
        lp_st_df = _extract_szn_flag_streaks(reg_lp_df, 'Is_Low_Scorer')
        if not lp_st_df.empty:
            lp_st_df = lp_st_df.sort_values(['Streak', 'Season_Sort', 'Start_Wk'], ascending=[False, True, True]).reset_index(drop=True)
            lp_st_df = apply_competition_rank(lp_st_df, 'Streak', round_digits=0)
            render_html_table(
                lp_st_df[['Rank', 'Season', 'Team', 'Streak', 'Weeks', 'Weekly Scores']],
                highlight_fn=lambda r: ['font-style: italic; color: #1e3a8a;' if '*' in str(r.get('Season', '')) else '' for _ in r.index]
            )
        else:
            st.info("No 2+ week Weekly Last Place streaks recorded since 2017.")

    elif rec_type == "Best & Worst Avg Weekly PF & PA Rank":
        st.write("### Best & Worst Season Average Weekly PF & PA Rank")
        st.caption("Average weekly scoring rank across all regular-season games in a season (`1.00` = #1 weekly scorer every week). For **PA Rank**, lower = faced tougher weekly opponents; higher = faced weaker weekly opponents.")
        if not s_agg.empty:
            c_rk1, c_rk2 = st.columns(2)
            with c_rk1:
                rk_metric = st.radio("Metric:", ["Avg Weekly PF Rank (Own Scoring)", "Avg Weekly PA Rank (Opponent Scoring)"], horizontal=True, key="rec_avg_rk_metric")
            with c_rk2:
                if "PF" in rk_metric:
                    rk_dir = st.radio("Ranking:", ["Best (Lowest Avg Rank)", "Worst (Highest Avg Rank)"], horizontal=True, key="rec_avg_rk_dir_pf")
                    sort_col = 'Avg_Wk_PF_Rk_Num'
                    disp_col = 'Avg Wk PF Rk'
                    pts_col = 'PF/G'
                    asc_rk = ("Best" in rk_dir)
                else:
                    rk_dir = st.radio("Ranking:", ["Toughest Schedule (Lowest Opp Rank)", "Easiest Schedule (Highest Opp Rank)"], horizontal=True, key="rec_avg_rk_dir_pa")
                    sort_col = 'Avg_Wk_PA_Rk_Num'
                    disp_col = 'Avg Wk PA Rk'
                    pts_col = 'PA/G'
                    asc_rk = ("Toughest" in rk_dir)
            rk_df = s_agg.sort_values([sort_col, 'Season'], ascending=[asc_rk, False]).reset_index(drop=True)
            rk_df = slice_top_n_with_ties(rk_df, sort_col, 15, round_digits=2)
            rk_df = apply_competition_rank(rk_df, sort_col, round_digits=2)
            has_26 = any(rk_df['Season'].astype(str) == '2026')
            rk_df['Season'] = rk_df['Season'].apply(lambda s: str(s))
            render_html_table(rk_df[['Rank', 'Season', 'Team', 'Record', disp_col, pts_col, 'Regular Season Finish', 'Playoff Outcome']])
        else:
            st.info("No season records available.")

    elif rec_type == "Most Consecutive 100+ Point Games":
        st.write("### Most Consecutive Games Scoring 100+ Points (≥ 100.0)")
        st.caption("Includes Regular Season, Playoffs, and Playoff Byes (`Game_Type` 1, 2, 4). Excludes Consolation / Last Place games (`Game_Type` 3).")
        st_mode_100 = st.radio("Streak Scope:", ["Spanning Across Seasons", "Single Season Only"], horizontal=True, key="rec_100pt_scope")
        elig_100 = games[games['Game_Type'].isin([1, 2, 4])].copy()
        if not elig_100.empty:
            elig_100['Season_Str'] = elig_100['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
            elig_100['Season_Int'] = pd.to_numeric(elig_100['Season_Str'], errors='coerce').fillna(0).astype(int)
            elig_100 = elig_100.sort_values(['Team_Name', 'Season_Int', 'Week_Num', 'Game_Type'])
            max_szn_100 = int(elig_100['Season_Int'].max())
            max_wk_100 = int(elig_100[elig_100['Season_Int'] == max_szn_100]['Week_Num'].max())

            st_rows_100 = []
            grp_keys = ['Team_Name'] if st_mode_100 == "Spanning Across Seasons" else ['Team_Name', 'Season_Str']
            for gk, grp in elig_100.groupby(grp_keys):
                tm_n = gk if isinstance(gk, str) else gk[0]
                curr = []
                for _, r in grp.iterrows():
                    pts_f = float(r['Actual_Points'])
                    szn_i = int(r['Season_Int'])
                    wk_i = int(r['Week_Num'])
                    gt_i = int(r['Game_Type'])
                    if round(pts_f, 2) >= 100.0:
                        curr.append((szn_i, wk_i, gt_i, pts_f))
                    else:
                        if len(curr) >= 3:
                            st_rows_100.append((tm_n, curr, False))
                        curr = []
                if len(curr) >= 3:
                    last_s, last_w, _, _ = curr[-1]
                    is_act = (last_s == max_szn_100 and last_w == max_wk_100)
                    st_rows_100.append((tm_n, curr, is_act))

            out_100 = []
            for tm_n, seq, is_act in st_rows_100:
                pts_list = [x[3] for x in seq]
                s0, w0 = seq[0][0], seq[0][1]
                s1, w1 = seq[-1][0], seq[-1][1]
                span_str = f"{s0} Wk {w0} – {s1} Wk {w1}" if s0 != s1 else f"{s0} (Wk {w0} – Wk {w1})"
                if is_act:
                    span_str += " (Active)"
                out_100.append({
                    'Team': tm_n,
                    'Streak': len(seq),
                    'Span': span_str,
                    'Avg PPG': f"{sum(pts_list)/len(pts_list):.1f}",
                    'Min / Max': f"{min(pts_list):.1f} / {max(pts_list):.1f}",
                    'Start_Sort': s0 * 100 + w0,
                    'Is_Active': is_act
                })
            if out_100:
                df_100 = pd.DataFrame(out_100).sort_values(['Streak', 'Start_Sort'], ascending=[False, False]).reset_index(drop=True)
                df_100 = slice_top_n_with_ties(df_100, 'Streak', 20, round_digits=0)
                df_100 = apply_competition_rank(df_100, 'Streak', round_digits=0)
                render_html_table(
                    df_100[['Rank', 'Team', 'Streak', 'Span', 'Avg PPG', 'Min / Max']],
                    highlight_fn=lambda r: ['font-style: italic; color: #1e3a8a;' if '(Active)' in str(r.get('Span', '')) else '' for _ in r.index]
                )
            else:
                st.info("No 3+ game 100+ point streaks found.")
        else:
            st.info("No eligible games available.")

    elif rec_type == "Top / Bottom N Weekly Scoring Streaks":
        st.write("### Top / Bottom N Weekly Scoring Streaks (Single Season)")
        st.caption("Consecutive regular-season weeks finishing inside the league's Top N or Bottom N weekly scorers (2017+; streaks reset each season).")
        c_tb1, c_tb2 = st.columns(2)
        with c_tb1:
            tb_dir = st.radio("Direction:", ["Top N Scorers", "Bottom N Scorers"], horizontal=True, key="rec_topbot_dir")
        with c_tb2:
            tb_n = st.radio("Weekly Rank Cutoff (N):", [2, 3, 4, 5, 6], horizontal=True, key="rec_topbot_n")

        reg_tb = games[(games['Game_Type'] == 1) & (games['Season_Num'] >= 2017)].copy()
        if not reg_tb.empty:
            reg_tb['Season_Str'] = reg_tb['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
            reg_tb['PF_Rk_Min'] = reg_tb.groupby(['Season_Str', 'Week_Num'])['Actual_Points'].rank(ascending=False, method='min').astype(int)
            reg_tb['Bot_Rk_Min'] = reg_tb.groupby(['Season_Str', 'Week_Num'])['Actual_Points'].rank(ascending=True, method='min').astype(int)
            if tb_dir == "Top N Scorers":
                reg_tb['Flag'] = reg_tb['PF_Rk_Min'] <= int(tb_n)
            else:
                reg_tb['Flag'] = reg_tb['Bot_Rk_Min'] <= int(tb_n)

            tb_out = []
            for (szn_s, tm_n), grp in reg_tb.sort_values('Week_Num').groupby(['Season_Str', 'Team_Name']):
                curr = []
                prev_wk = None
                for _, r in grp.iterrows():
                    wk_i = int(r['Week_Num'])
                    pts_f = float(r['Actual_Points'])
                    rk_i = int(r['PF_Rk_Min'])
                    if bool(r['Flag']):
                        if curr and prev_wk is not None and wk_i == prev_wk + 1:
                            curr.append((wk_i, rk_i, pts_f))
                        else:
                            if len(curr) >= 2:
                                tb_out.append((szn_s, tm_n, curr))
                            curr = [(wk_i, rk_i, pts_f)]
                    else:
                        if len(curr) >= 2:
                            tb_out.append((szn_s, tm_n, curr))
                        curr = []
                    prev_wk = wk_i
                if len(curr) >= 2:
                    tb_out.append((szn_s, tm_n, curr))

            tb_rows = []
            for szn_s, tm_n, seq in tb_out:
                tb_rows.append({
                    'Season': szn_s,
                    'Season_Sort': int(szn_s) if str(szn_s).isdigit() else 0,
                    'Start_Wk': int(seq[0][0]),
                    'Team': tm_n,
                    'Streak': len(seq),
                    'Weeks': f"W{seq[0][0]} - W{seq[-1][0]}",
                    'Weekly Ranks': ", ".join(f"#{x[1]}" for x in seq),
                    'Weekly Scores': ", ".join(f"{x[2]:.1f}" for x in seq)
                })
            if tb_rows:
                tb_df = pd.DataFrame(tb_rows).sort_values(['Streak', 'Season_Sort', 'Start_Wk'], ascending=[False, False, True]).reset_index(drop=True)
                tb_df = slice_top_n_with_ties(tb_df, 'Streak', 15, round_digits=0)
                tb_df = apply_competition_rank(tb_df, 'Streak', round_digits=0)
                render_html_table(
                    tb_df[['Rank', 'Season', 'Team', 'Streak', 'Weeks', 'Weekly Ranks', 'Weekly Scores']],
                    highlight_fn=lambda r: ['font-style: italic; color: #1e3a8a;' if '*' in str(r.get('Season', '')) else '' for _ in r.index]
                )
            else:
                st.info(f"No 2+ week {tb_dir.replace('N', str(tb_n))} streaks found.")
        else:
            st.info("No regular season games available.")

    elif rec_type == "Playoff Odds Comebacks & Collapses":
        st.write("### Playoff Odds Comebacks & Collapses (2017-2025)")
        odds_rows = load_historical_odds_summary_v1()
        if not odds_rows:
            st.info("Historical odds archive (`historical_odds_summary.json`) not found.")
        else:
            oc_mode = st.radio(
                "View:",
                ["Worst Odds to Make Playoffs (Comebacks)", "Best Odds to Miss Playoffs (Collapses)"],
                horizontal=True,
                key="rec_odds_cc_mode"
            )
            max_wk_by_szn = games[games['Game_Type'] == 1].groupby(
                games['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
            )['Week_Num'].max().to_dict()
            final_rec_map = {(str(r['Season']), str(r['Team'])): str(r['Record']) for _, r in s_comp.iterrows()} if not s_comp.empty else {}

            comebacks = {}
            collapses = {}
            for r_w in odds_rows:
                szn_s = str(r_w['Season']).replace('.0', '').strip()
                if szn_s not in completed_playoff_seasons:
                    continue
                wk_i = int(r_w['Week'])
                max_wk = int(max_wk_by_szn.get(szn_s, 14))
                if wk_i >= max_wk:
                    continue
                tm_n = str(r_w['Team']).strip()
                p_val = float(r_w['Prob'])
                entry = {
                    'Season': szn_s,
                    'Team': tm_n,
                    'Week': f"Week {wk_i}",
                    'Wk_Num': wk_i,
                    'Record at Week': str(r_w.get('Record', '')),
                    'Prob_Num': p_val,
                    'Playoff %': str(r_w.get('Playoff_Pct', f"{p_val*100.0:.1f}%")),
                    'Playoff ML': str(r_w.get('Playoff_ML', '')),
                    'Final Record': final_rec_map.get((szn_s, tm_n), ''),
                    'Regular Season Finish': rs_map.get((szn_s, tm_n), ''),
                    'Playoff Outcome': po_map.get((szn_s, tm_n), '')
                }
                made_po = (szn_s, tm_n) in po_map
                key_st = (szn_s, tm_n)
                if made_po:
                    prev = comebacks.get(key_st)
                    if prev is None or p_val < prev['Prob_Num'] - 1e-9 or (abs(p_val - prev['Prob_Num']) <= 1e-9 and wk_i > prev['Wk_Num']):
                        comebacks[key_st] = entry
                else:
                    prev = collapses.get(key_st)
                    if prev is None or p_val > prev['Prob_Num'] + 1e-9 or (abs(p_val - prev['Prob_Num']) <= 1e-9 and wk_i > prev['Wk_Num']):
                        collapses[key_st] = entry

            if oc_mode.startswith("Worst Odds"):
                cb_df = pd.DataFrame(list(comebacks.values()))
                if not cb_df.empty:
                    cb_df = cb_df[(cb_df['Prob_Num'] * 100.0).round(1) <= 20.0].copy()
                if not cb_df.empty:
                    cb_df = cb_df.sort_values(['Prob_Num', 'Wk_Num', 'Season'], ascending=[True, False, False]).reset_index(drop=True)
                    cb_df = apply_competition_rank(cb_df, 'Prob_Num', round_digits=3)
                    render_html_table(cb_df[['Rank', 'Season', 'Team', 'Week', 'Record at Week', 'Playoff %', 'Playoff ML', 'Final Record', 'Regular Season Finish', 'Playoff Outcome']])
                else:
                    st.info("No playoff comebacks found at 20.0% or lower.")
            else:
                cl_df = pd.DataFrame(list(collapses.values()))
                if not cl_df.empty:
                    cl_df = cl_df[(cl_df['Prob_Num'] * 100.0).round(1) >= 80.0].copy()
                if not cl_df.empty:
                    cl_df = cl_df.sort_values(['Prob_Num', 'Wk_Num', 'Season'], ascending=[False, False, False]).reset_index(drop=True)
                    cl_df = apply_competition_rank(cl_df, 'Prob_Num', round_digits=3)
                    render_html_table(cl_df[['Rank', 'Season', 'Team', 'Week', 'Record at Week', 'Playoff %', 'Playoff ML', 'Final Record', 'Regular Season Finish']])
                else:
                    st.info("No playoff collapses found at 80.0% or higher.")

    elif rec_type == "Team Record - Highest Score":
        scores = [{'Team': t, 'Points_Num': float(games[games['Team_Name']==t].loc[games[games['Team_Name']==t]['Actual_Points'].idxmax()]['Actual_Points']), 'Points': f"{float(games[games['Team_Name']==t].loc[games[games['Team_Name']==t]['Actual_Points'].idxmax()]['Actual_Points']):.1f}", 'Season': str(games[games['Team_Name']==t].loc[games[games['Team_Name']==t]['Actual_Points'].idxmax()]['Season']).replace('.0',''), 'Week': games[games['Team_Name']==t].loc[games[games['Team_Name']==t]['Actual_Points'].idxmax()]['Week'], 'Opponent': games[games['Team_Name']==t].loc[games[games['Team_Name']==t]['Actual_Points'].idxmax()]['Opponent_Team_Name']} for t in teams_no_cam if not games[games['Team_Name']==t].empty]
        if scores:
            df = pd.DataFrame(scores).sort_values(['Points_Num', 'Season'], ascending=[False, False]).reset_index(drop=True)
            df = apply_competition_rank(df, 'Points_Num', round_digits=1)
            render_html_table(df[['Rank', 'Team', 'Points', 'Season', 'Week', 'Opponent']])

    elif rec_type == "Team Record - Lowest Score":
        scores = [{'Team': t, 'Points_Num': float(games[(games['Team_Name']==t) & (games['Game_Type'].isin([1, 2])) & (games['Actual_Points']>0)].loc[games[(games['Team_Name']==t) & (games['Game_Type'].isin([1, 2])) & (games['Actual_Points']>0)]['Actual_Points'].idxmin()]['Actual_Points']), 'Points': f"{float(games[(games['Team_Name']==t) & (games['Game_Type'].isin([1, 2])) & (games['Actual_Points']>0)].loc[games[(games['Team_Name']==t) & (games['Game_Type'].isin([1, 2])) & (games['Actual_Points']>0)]['Actual_Points'].idxmin()]['Actual_Points']):.1f}", 'Season': str(games[(games['Team_Name']==t) & (games['Game_Type'].isin([1, 2])) & (games['Actual_Points']>0)].loc[games[(games['Team_Name']==t) & (games['Game_Type'].isin([1, 2])) & (games['Actual_Points']>0)]['Actual_Points'].idxmin()]['Season']).replace('.0',''), 'Week': games[(games['Team_Name']==t) & (games['Game_Type'].isin([1, 2])) & (games['Actual_Points']>0)].loc[games[(games['Team_Name']==t) & (games['Game_Type'].isin([1, 2])) & (games['Actual_Points']>0)]['Actual_Points'].idxmin()]['Week'], 'Opponent': games[(games['Team_Name']==t) & (games['Game_Type'].isin([1, 2])) & (games['Actual_Points']>0)].loc[games[(games['Team_Name']==t) & (games['Game_Type'].isin([1, 2])) & (games['Actual_Points']>0)]['Actual_Points'].idxmin()]['Opponent_Team_Name']} for t in teams_no_cam if not games[(games['Team_Name']==t) & (games['Game_Type'].isin([1, 2])) & (games['Actual_Points']>0)].empty]
        if scores:
            df = pd.DataFrame(scores).sort_values(['Points_Num', 'Season'], ascending=[True, False]).reset_index(drop=True)
            df = apply_competition_rank(df, 'Points_Num', round_digits=1)
            render_html_table(df[['Rank', 'Team', 'Points', 'Season', 'Week', 'Opponent']])

    elif rec_type == "Weekly Bag by Team":
        data = [{'Team': t, **{s: int(games[(games['Team_Name']==t) & (games['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()==s) & (games['Is_High_Scorer'])]['Is_High_Scorer'].sum()) for s in bag_szns}, 'Total': int(games[(games['Team_Name']==t) & (games['Season'].isin(bag_szns)) & (games['Is_High_Scorer'])]['Is_High_Scorer'].sum())} for t in teams_no_cam]
        render_html_table(pd.DataFrame(data).sort_values(['Total', 'Team'], ascending=[False, True])[['Team'] + bag_szns + ['Total']])

    elif rec_type == "Weekly Last Place Score by Team":
        reg = games[(games['Game_Type'] == 1) & (games['Season_Num'] >= 2017)].copy()
        min_p = reg.groupby(['Season', 'Week'])['Actual_Points'].transform('min')
        reg['Is_Low'] = (reg['Actual_Points'] == min_p)
        data = [{'Team': t, **{s: int(reg[(reg['Team_Name']==t) & (reg['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()==s)]['Is_Low'].sum()) for s in lp_szns}, 'Total': int(reg[(reg['Team_Name']==t) & (reg['Season'].isin(lp_szns))]['Is_Low'].sum())} for t in teams]
        render_html_table(pd.DataFrame(data).sort_values(['Total', 'Team'], ascending=[False, True])[['Team'] + lp_szns + ['Total']])

    elif rec_type == "Longest Head-to-Head Streaks":
        st.write("### Longest Head-to-Head Streaks")
        st.write("Longest consecutive head-to-head winning streaks of 6 or more games by one manager over another (Regular Season & Championship Playoffs only; consolation games excluded).")

        comp_g = games[
            games['Game_Type'].isin([1, 2]) &
            (games['Team_Name'].str.upper() != 'CAM') &
            (games['Opponent_Team_Name'].str.upper() != 'CAM')
        ].copy()
        comp_g['Season_Num'] = pd.to_numeric(comp_g['Season'], errors='coerce')
        comp_g['Week_Num'] = pd.to_numeric(comp_g['Week'], errors='coerce')
        comp_g = comp_g.sort_values(['Season_Num', 'Week_Num', 'Game_Type'])

        h2h_streaks = []
        for (tm, opp), m_grp in comp_g.groupby(['Team_Name', 'Opponent_Team_Name']):
            m_list = m_grp.to_dict('records')
            curr_streak = 0
            po_games = []
            start_r = None
            end_r = None

            for row in m_list:
                if row['W'] == 1:
                    if curr_streak == 0:
                        start_r = row
                        po_games = []
                    curr_streak += 1
                    if row['Game_Type'] == 2:
                        rnd = str(row.get('Playoff_Round', '')).strip()
                        szn = str(row['Season']).replace('.0', '').strip()
                        rnd_clean = rnd.title() if rnd else "Playoffs"
                        po_games.append(f"{rnd_clean} {szn}")
                    end_r = row
                else:
                    if curr_streak >= 6:
                        s_lbl = f"{str(start_r['Season']).replace('.0','')}, W{start_r['Week']}"
                        e_lbl = f"{str(end_r['Season']).replace('.0','')}, W{end_r['Week']}"
                        span_str = s_lbl if curr_streak == 1 else f"{s_lbl} to {e_lbl}"
                        po_str = ", ".join(po_games)
                        h2h_streaks.append({
                            'Team': tm,
                            'Opponent': opp,
                            'Streak_Num': curr_streak,
                            'Streak': str(curr_streak),
                            'Span': span_str,
                            'Playoffs': po_str,
                            'Is_Active': False,
                            'End_Season': float(end_r['Season_Num']),
                            'End_Week': float(end_r['Week_Num'])
                        })
                    curr_streak = 0
                    po_games = []
                    start_r = None
                    end_r = None

            if curr_streak >= 6:
                s_lbl = f"{str(start_r['Season']).replace('.0','')}, W{start_r['Week']}"
                e_lbl = f"{str(end_r['Season']).replace('.0','')}, W{end_r['Week']}"
                span_str = s_lbl if curr_streak == 1 else f"{s_lbl} to {e_lbl}"
                po_str = ", ".join(po_games)
                h2h_streaks.append({
                    'Team': tm,
                    'Opponent': opp,
                    'Streak_Num': curr_streak,
                    'Streak': f"{curr_streak}*",
                    'Span': span_str,
                    'Playoffs': po_str,
                    'Is_Active': True,
                    'End_Season': float(end_r['Season_Num']),
                    'End_Week': float(end_r['Week_Num'])
                })

        if h2h_streaks:
            df_h2h = pd.DataFrame(h2h_streaks)
            df_h2h = df_h2h.sort_values(['Streak_Num', 'End_Season', 'End_Week'], ascending=[False, False, False]).reset_index(drop=True)
            df_h2h = apply_competition_rank(df_h2h, 'Streak_Num', round_digits=0)

            hl_active = lambda r: ['font-weight: bold; color: #1e3a8a;' if '*' in str(r.get('Streak','')) else '' for _ in r.index]
            render_html_table(df_h2h[['Rank', 'Team', 'Opponent', 'Streak', 'Span', 'Playoffs']], highlight_fn=hl_active)
            if any(df_h2h['Is_Active']):
                st.caption(r"\* *Active streak unbroken through the most recent head-to-head matchup.*")
        else:
            st.info("No head-to-head streaks of 6 or more games on record.")

    elif rec_type == "Weekly Scoring Rank Heatmap":
        st.write("### Weekly Scoring Rank Heatmap")
        st.write("Weekly score rankings of each team during the regular season. Green indicates a matchup win and red indicates a loss. The dashed line divides the top half from the bottom half.")

        c1, c2 = st.columns([2, 2])
        with c1:
            sel_heat_szn = st.selectbox("Select Season:", seasons_list, key="heat_szn_select")
        with c2:
            st.write("")
            st.write("")
            show_pts = st.checkbox("Show Points with Team Name", value=False, key="heat_show_pts")

        szn_g = games[(games['Season'] == str(sel_heat_szn)) & (games['Game_Type'] == 1)].copy()
        if not szn_g.empty:
            weeks_in_szn = sorted(szn_g['Week_Num'].dropna().unique().astype(int))
            all_teams_in_szn = sorted(szn_g['Team_Name'].dropna().unique().tolist())
            total_teams = len(all_teams_in_szn)
            median_rank = total_teams // 2 if total_teams > 0 else 6

            week_rankings = {}
            for w in weeks_in_szn:
                wk_df = szn_g[szn_g['Week_Num'] == w].sort_values(by=['Actual_Points'], ascending=False).reset_index(drop=True)
                for r_idx, row in wk_df.iterrows():
                    r_num = r_idx + 1
                    t_name = str(row['Team_Name']).strip()
                    pts = float(row['Actual_Points'])
                    outcome = 'win' if row['W'] == 1 else ('loss' if row['L'] == 1 else 'tie')
                    week_rankings[(r_num, w)] = (t_name, pts, outcome)

            html_rows = []
            header_cells = '<th style="border: 1px solid #c0c0c0; background-color: #f2f2f2; padding: 6px 12px; font-weight: 700;">Rank</th>'
            for w in weeks_in_szn:
                header_cells += f'<th style="border: 1px solid #c0c0c0; background-color: #f2f2f2; padding: 6px 14px; font-weight: 700;">{w}</th>'
            html_rows.append(f'<thead><tr>{header_cells}</tr></thead><tbody>')

            for r_num in range(1, total_teams + 1):
                is_median_row = (r_num == median_rank)
                row_border_style = "border-bottom: 2.5px dashed #111111;" if is_median_row else "border-bottom: 1px solid #c0c0c0;"

                cells = f'<td style="border: 1px solid #c0c0c0; {row_border_style} background-color: #f9f9f9; font-weight: 700; padding: 6px 10px;">{r_num}</td>'
                for w in weeks_in_szn:
                    entry = week_rankings.get((r_num, w), None)
                    if entry:
                        t_name, pts, outcome = entry
                        if outcome == 'win':
                            bg_color = "#d9ead3"
                            text_color = "#155724"
                        elif outcome == 'loss':
                            bg_color = "#f4cccc"
                            text_color = "#721c24"
                        else:
                            bg_color = "#fff2cc"
                            text_color = "#7f6000"

                        disp_text = f"{t_name} ({pts:.1f})" if show_pts else t_name
                        cells += f'<td style="border: 1px solid #c0c0c0; {row_border_style} background-color: {bg_color}; color: {text_color}; padding: 6px 10px; white-space: nowrap;">{disp_text}</td>'
                    else:
                        cells += f'<td style="border: 1px solid #c0c0c0; {row_border_style} background-color: #ffffff; color: #888888; padding: 6px 10px;">-</td>'

                html_rows.append(f'<tr>{cells}</tr>')

            html_rows.append('</tbody>')
            full_table_html = f'<table style="width: auto; border-collapse: collapse; text-align: center; font-size: 14px; margin-top: 15px;">{"".join(html_rows)}</table>'
            st.markdown(full_table_html, unsafe_allow_html=True)
        else:
            st.info("No regular season matchup data found for the selected season.")

    elif rec_type == "NFL Franchise Usage Matrix (12 Teams x 32 NFL Teams)":
        st.write("### NFL Franchise Usage Matrix (12 Fantasy Teams x 32 NFL Teams)")
        st.write("Cross-tabulated reliance of all 12 fantasy franchises across all 32 NFL teams (Starters in Regular Season & Playoffs).")

        c1, c2 = st.columns([1.5, 2])
        with c1:
            sel_nfl_szn = st.selectbox("Season:", ["All-Time"] + seasons_list, key="nfl_mat_szn")
        with c2:
            sel_nfl_met = st.radio("Metric:", ["Total Fantasy Points", "Total Starts"], horizontal=True, key="nfl_mat_met")

        slot_c = 'Slot' if 'Slot' in box_df.columns else ('Lineup_Slot' if 'Lineup_Slot' in box_df.columns else 'Position')
        name_c = 'Player_Name' if 'Player_Name' in box_df.columns else 'Player'
        pts_c = 'Actual_Points' if 'Actual_Points' in box_df.columns else 'Points'
        nfl_c = next((c for c in ['Pro_Team', 'NFL_Team', 'ProTeam', 'NFL', 'Team_Abbrev', 'Team_Abbr', 'Pro_Team_Abbrev', 'Pro Team', 'NFL Team'] if c in box_df.columns), None)

        b_mat = box_df.copy()
        b_mat['Season_Str'] = b_mat['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        b_mat['Week_Num'] = pd.to_numeric(b_mat['Week'], errors='coerce').fillna(0).astype(int)
        b_mat['Team_Str'] = b_mat['Team_Name'].astype(str).str.strip()
        b_mat['NFL_Clean'] = b_mat[nfl_c].fillna('').astype(str).str.strip().str.upper() if nfl_c else ""
        b_mat['Pts_Num'] = pd.to_numeric(b_mat[pts_c], errors='coerce').fillna(0)

        starters_mat = b_mat[~b_mat[slot_c].astype(str).str.strip().str.upper().isin(['BE', 'IR', 'BENCH'])].copy()
        del b_mat

        el_games_mat = games[games['Game_Type'].isin([1, 2, 4]) & (games['Team_Name'].str.upper() != 'CAM')][['Season', 'Week', 'Team_Name']].drop_duplicates()
        el_games_mat['Season_Str'] = el_games_mat['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        el_games_mat['Week_Num'] = pd.to_numeric(el_games_mat['Week'], errors='coerce').fillna(0).astype(int)
        el_games_mat['Team_Str'] = el_games_mat['Team_Name'].astype(str).str.strip()

        merged_mat = pd.merge(
            starters_mat,
            el_games_mat[['Season_Str', 'Week_Num', 'Team_Str']],
            on=['Season_Str', 'Week_Num', 'Team_Str'],
            how='inner'
        )
        del starters_mat, el_games_mat

        if sel_nfl_szn != "All-Time":
            merged_mat = merged_mat[merged_mat['Season_Str'] == str(sel_nfl_szn)]

        def map_mat_nfl(row):
            abbr = row['NFL_Clean']
            if abbr in NFL_ABBR_TO_FULL:
                return NFL_ABBR_TO_FULL[abbr]
            p_str = str(row[name_c]).upper()
            for full_name, nicks, abbrs in NFL_32_DEFENSES:
                if abbr in abbrs or any(nick in p_str for nick in nicks):
                    return full_name
            return None

        merged_mat['Mapped_NFL_Team'] = merged_mat.apply(map_mat_nfl, axis=1)
        valid_mat = merged_mat[merged_mat['Mapped_NFL_Team'].notnull()].copy()
        del merged_mat

        if not valid_mat.empty:
            agg_mat = valid_mat.groupby(['Mapped_NFL_Team', 'Team_Str']).agg(
                Starts=('Pts_Num', 'count'),
                Points=('Pts_Num', 'sum')
            ).reset_index()

            val_metric = 'Points' if sel_nfl_met == "Total Fantasy Points" else 'Starts'
            pivot_mat = agg_mat.pivot(index='Mapped_NFL_Team', columns='Team_Str', values=val_metric).fillna(0)

            pivot_mat = pivot_mat.reindex(ALL_32_NFL_TEAMS, fill_value=0.0)
            for tm in teams_no_cam:
                if tm not in pivot_mat.columns:
                    pivot_mat[tm] = 0.0
            pivot_mat = pivot_mat[teams_no_cam]

            table_mat = pivot_mat.copy()
            table_mat['Total'] = table_mat[teams_no_cam].sum(axis=1)
            table_mat = table_mat.sort_values('Total', ascending=False)

            table_disp = pd.DataFrame(index=table_mat.index)
            for col in table_mat.columns:
                if val_metric == 'Points':
                    table_disp[col] = table_mat[col].map(lambda v: f"{float(v):,.1f}")
                else:
                    table_disp[col] = table_mat[col].map(lambda v: f"{int(v):,}")

            table_disp = table_disp.reset_index().rename(columns={'Mapped_NFL_Team': 'NFL Team'})

            tot_row = {'NFL Team': 'TOTAL'}
            for col in teams_no_cam + ['Total']:
                raw_sum = table_mat[col].sum()
                tot_row[col] = f"{raw_sum:,.1f}" if val_metric == 'Points' else f"{int(raw_sum):,}"

            table_disp = pd.concat([table_disp, pd.DataFrame([tot_row])], ignore_index=True)
            hl_tot = lambda r: ['font-weight: bold; background-color: #f2f2f2;' if str(r.get('NFL Team','')).upper() == 'TOTAL' else '' for _ in r.index]
            render_html_table(table_disp, left_align_cols=['NFL Team'], highlight_fn=hl_tot)
        else:
            st.info("No starter data found for the selected season.")

    elif rec_type == "Most & Least Used NFL Teams by Manager":
        st.write("### Most & Least Used NFL Teams by Manager")
        st.caption("Each manager's most relied-upon and most avoided NFL franchises across all 32 teams (Starters in Regular Season & Playoffs).")

        c1, c2 = st.columns([1.5, 2])
        with c1:
            sel_ml_szn = st.selectbox("Season:", ["All-Time"] + seasons_list, key="nfl_ml_szn")
        with c2:
            sel_ml_met = st.radio("Metric:", ["Total Starts", "Total Fantasy Points"], horizontal=True, key="nfl_ml_met")

        slot_c = 'Slot' if 'Slot' in box_df.columns else ('Lineup_Slot' if 'Lineup_Slot' in box_df.columns else 'Position')
        name_c = 'Player_Name' if 'Player_Name' in box_df.columns else 'Player'
        pts_c = 'Actual_Points' if 'Actual_Points' in box_df.columns else 'Points'
        nfl_c = next((c for c in ['Pro_Team', 'NFL_Team', 'ProTeam', 'NFL', 'Team_Abbrev', 'Team_Abbr', 'Pro_Team_Abbrev', 'Pro Team', 'NFL Team'] if c in box_df.columns), None)

        b_ml = box_df.copy()
        b_ml['Season_Str'] = b_ml['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        b_ml['Week_Num'] = pd.to_numeric(b_ml['Week'], errors='coerce').fillna(0).astype(int)
        b_ml['Team_Str'] = b_ml['Team_Name'].astype(str).str.strip()
        b_ml['NFL_Clean'] = b_ml[nfl_c].fillna('').astype(str).str.strip().str.upper() if nfl_c else ""
        b_ml['Pts_Num'] = pd.to_numeric(b_ml[pts_c], errors='coerce').fillna(0.0)

        st_ml = b_ml[~b_ml[slot_c].astype(str).str.strip().str.upper().isin(['BE', 'IR', 'BENCH'])].copy()
        el_ml = games[games['Game_Type'].isin([1, 2, 4]) & (games['Team_Name'].str.upper() != 'CAM')][['Season', 'Week', 'Team_Name']].drop_duplicates()
        el_ml['Season_Str'] = el_ml['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        el_ml['Week_Num'] = pd.to_numeric(el_ml['Week'], errors='coerce').fillna(0).astype(int)
        el_ml['Team_Str'] = el_ml['Team_Name'].astype(str).str.strip()

        m_ml = pd.merge(st_ml, el_ml[['Season_Str', 'Week_Num', 'Team_Str']], on=['Season_Str', 'Week_Num', 'Team_Str'], how='inner')
        if sel_ml_szn != "All-Time":
            m_ml = m_ml[m_ml['Season_Str'] == str(sel_ml_szn)]

        def _map_ml_nfl(row):
            abbr = row['NFL_Clean']
            if abbr in NFL_ABBR_TO_FULL:
                return NFL_ABBR_TO_FULL[abbr]
            p_str = str(row[name_c]).upper()
            for full_name, nicks, abbrs in NFL_32_DEFENSES:
                if abbr in abbrs or any(nick in p_str for nick in nicks):
                    return full_name
            return None

        m_ml['Mapped_NFL_Team'] = m_ml.apply(_map_ml_nfl, axis=1)
        v_ml = m_ml[m_ml['Mapped_NFL_Team'].notnull()].copy()

        if v_ml.empty:
            st.info("No starter data found for the selected season.")
        else:
            agg_ml = v_ml.groupby(['Mapped_NFL_Team', 'Team_Str']).agg(
                Starts=('Pts_Num', 'count'),
                Points=('Pts_Num', 'sum')
            ).reset_index()
            is_pts = (sel_ml_met == "Total Fantasy Points")
            val_c = 'Points' if is_pts else 'Starts'
            piv = agg_ml.pivot(index='Mapped_NFL_Team', columns='Team_Str', values=val_c).fillna(0.0)
            piv = piv.reindex(ALL_32_NFL_TEAMS, fill_value=0.0)

            def _fmt_val(v):
                return f"{float(v):,.1f} pts" if is_pts else f"{int(round(v)):,} starts"

            def _fmt_ties(s_sub, val_num):
                nms = sorted(s_sub.index.tolist())
                if len(nms) == 1:
                    return f"{nms[0]} ({_fmt_val(val_num)})"
                if len(nms) <= 3:
                    return f"{', '.join(nms)} ({_fmt_val(val_num)})"
                return f"{len(nms)} teams tied ({_fmt_val(val_num)}): {', '.join(nms[:3])}..."

            sum_rows = []
            for tm in sorted(teams_no_cam):
                if tm not in piv.columns:
                    continue
                ser = piv[tm]
                max_v = float(ser.max())
                min_v = float(ser.min())
                most_str = _fmt_ties(ser[ser >= max_v - 1e-6], max_v)
                rem_ser = ser[ser < max_v - 1e-6]
                if not rem_ser.empty:
                    sec_v = float(rem_ser.max())
                    sec_str = _fmt_ties(rem_ser[rem_ser >= sec_v - 1e-6], sec_v)
                else:
                    sec_str = "-"
                least_str = _fmt_ties(ser[ser <= min_v + 1e-6], min_v)
                sum_rows.append({
                    'Manager': tm,
                    'Most Used NFL Team': most_str,
                    '2nd Most Used': sec_str,
                    'Least Used NFL Team': least_str,
                    '_sort': max_v
                })
            ml_df = pd.DataFrame(sum_rows).sort_values('_sort', ascending=False).drop(columns=['_sort']).reset_index(drop=True)
            render_html_table(ml_df, left_align_cols=['Manager', 'Most Used NFL Team', '2nd Most Used', 'Least Used NFL Team'])

    elif rec_type == "Age Records (Players & Lineups)":
        st.write("### Age Records (Players & Starting Lineups)")
        st.caption("Exact player age calculated from DOB on NFL game date (2019–present). D/ST is excluded from average starting lineup age.")
        age_p_df, age_l_df = get_age_records(box_df, games, len(box_df))

        c_a1, c_a2 = st.columns([2.5, 1.5])
        with c_a1:
            age_sub = st.radio(
                "View:",
                ["Oldest Players Started", "Youngest Players Started", "Oldest Avg Starting Lineups", "Youngest Avg Starting Lineups"],
                horizontal=True,
                key="rec_age_sub"
            )
        if age_sub in ["Oldest Players Started", "Youngest Players Started"]:
            with c_a2:
                age_dedup = st.radio("Player Listing:", ["Unique Players", "All Starts"], horizontal=True, key="rec_age_dedup")
            if age_p_df.empty:
                st.info("No player age records available.")
            else:
                is_old = age_sub.startswith("Oldest")
                df_a = age_p_df.sort_values(['Age_Days', 'Season_Num', 'Week_Num'], ascending=[not is_old, False, False]).copy()
                if age_dedup == "Unique Players":
                    df_a = df_a.drop_duplicates(subset=['Player'], keep='first')
                df_a = df_a.reset_index(drop=True)
                df_a = slice_top_n_with_ties(df_a, 'Age_Days', 25, round_digits=0)
                df_a = apply_competition_rank(df_a, 'Age_Days', round_digits=0)
                df_a['Age'] = df_a.apply(lambda r: f"{r['Age_Yrs']:.2f} ({r['Age_Display']})", axis=1)
                df_a['Pts'] = df_a.apply(lambda r: make_box_link(f"{float(r['Pts_Num']):.1f}", r['Season_Str'], r['Week_Num'], r['Team']), axis=1)
                disp_a = df_a[['Rank', 'Player', 'Pos', 'Age', 'Team', 'Season_Str', 'Week_Num', 'Type', 'Result', 'Pts']].rename(
                    columns={'Season_Str': 'Season', 'Week_Num': 'Week'}
                )
                render_html_table(disp_a, left_align_cols=['Player'])
        else:
            if age_l_df.empty:
                st.info("No lineup age records available.")
            else:
                is_old = age_sub.startswith("Oldest")
                df_l = age_l_df.sort_values(['Avg_Age_Yrs', 'Season_Num', 'Week_Num'], ascending=[not is_old, False, False]).reset_index(drop=True)
                df_l = slice_top_n_with_ties(df_l, 'Avg_Age_Yrs', 25, round_digits=2)
                df_l = apply_competition_rank(df_l, 'Avg_Age_Yrs', round_digits=2)
                df_l['Avg Age'] = df_l['Avg_Age_Yrs'].apply(lambda x: f"{x:.2f} yrs")
                df_l['Score'] = df_l.apply(lambda r: make_box_link(f"{float(r['Team_Pts']):.1f}", r['Season_Str'], r['Week_Num'], r['Team']), axis=1)
                disp_l = df_l[['Rank', 'Team', 'Season_Str', 'Week_Num', 'Type', 'Avg Age', 'Oldest_Starter', 'Youngest_Starter', 'Result', 'Score']].rename(
                    columns={'Season_Str': 'Season', 'Week_Num': 'Week', 'Oldest_Starter': 'Oldest Starter', 'Youngest_Starter': 'Youngest Starter'}
                )
                render_html_table(disp_l, left_align_cols=['Oldest Starter', 'Youngest Starter'])

    elif rec_type == "Negative Starter Heartbreaks":
        st.write("### Negative Starter Heartbreaks")
        st.write("Games where a team started a player who scored negative points (`< 0.0`) and lost by **less** than those negative points (leaving the lineup slot empty for `0.0` would have won or tied the game).")
        df_neg, _, _, _ = get_kicker_margin_and_onesie_records(box_df, games, len(box_df))
        if not df_neg.empty:
            df_neg = apply_competition_rank(df_neg, 'Margin_Num', round_digits=2)
            df_neg['Actual Score'] = df_neg.apply(lambda r: make_box_link(r['Actual Score'], r['Season'], r['Week'], r['Loser']), axis=1)
            cols = ['Rank', 'Season', 'Week', 'Loser', 'Winner', 'Actual Score', 'Loss Margin', 'Negative Starter', 'Starter Pts', 'Score w/ Empty Slot (0.0)']
            render_html_table(df_neg[cols])
        else:
            st.info("No losses found where benching a negative starter for 0.0 would have flipped the outcome.")

    elif rec_type == "Managerial Regret (Bench Heartbreaks)":
        st.write("### Managerial Regret (Bench Heartbreaks)")
        st.write("Losses that would have been **Wins** with a single legal 1-for-1 starter-for-bench swap on that manager's roster.")
        _, df_reg, _, _ = get_kicker_margin_and_onesie_records(box_df, games, len(box_df))
        if not df_reg.empty:
            reg_sort = st.radio("Sort By:", ["Smallest Loss Margin (Closest Heartbreaks)", "Most Points Left on Bench (Biggest Swap Swing)"], horizontal=True, key="regret_sort_mode")
            if reg_sort.startswith("Most"):
                df_reg = df_reg.sort_values(['Gain_Num', 'Margin_Num'], ascending=[False, True]).reset_index(drop=True)
                df_reg = slice_top_n_with_ties(df_reg, 'Gain_Num', 30, round_digits=1)
                df_reg = apply_competition_rank(df_reg, 'Gain_Num', round_digits=1)
            else:
                df_reg = df_reg.sort_values(['Margin_Num', 'Gain_Num'], ascending=[True, False]).reset_index(drop=True)
                df_reg = slice_top_n_with_ties(df_reg, 'Margin_Num', 30, round_digits=1)
                df_reg = apply_competition_rank(df_reg, 'Margin_Num', round_digits=1)
            df_reg['Actual Score'] = df_reg.apply(lambda r: make_box_link(r['Actual Score'], r['Season'], r['Week'], r['Loser']), axis=1)
            cols = ['Rank', 'Season', 'Week', 'Loser', 'Winner', 'Actual Score', 'Loss Margin', 'Started', 'On Bench', 'Points Left on Bench', 'Hypothetical Score']
            render_html_table(df_reg[cols], left_align_cols=['Started', 'On Bench'])
        else:
            st.info("No bench heartbreak games found.")

    elif rec_type == "Kicker Margin Games":
        st.write("### Kicker Margin Games")
        st.write("Games where the final win/loss outcome would have **flipped** if Kickers were removed for both teams.")
        _, _, df_kfl, _ = get_kicker_margin_and_onesie_records(box_df, games, len(box_df))
        if not df_kfl.empty:
            st.markdown(f"**Total Games Flipped by Kickers (2017–2026):** **`{len(df_kfl)}`**")
            # Also show manager net Kicker Luck summary
            w_cnts = df_kfl['Actual Winner'].value_counts().to_dict()
            l_cnts = df_kfl['Actual Loser'].value_counts().to_dict()
            all_k_tms = sorted(list(set(list(w_cnts.keys()) + list(l_cnts.keys()))))
            k_sum = []
            for tm in all_k_tms:
                kw = w_cnts.get(tm, 0)
                kl = l_cnts.get(tm, 0)
                k_sum.append({'Team': tm, 'Won Because of Kicker': kw, 'Lost Because of Kicker': kl, 'Net_Num': kw - kl, 'Net Kicker Wins': f"{kw - kl:+d}" if (kw - kl) != 0 else "0"})
            k_sum_df = pd.DataFrame(k_sum).sort_values(['Net_Num', 'Won Because of Kicker'], ascending=[False, False]).reset_index(drop=True)
            with st.expander("View Net Kicker Margin Standings by Manager", expanded=False):
                render_html_table(k_sum_df[['Team', 'Won Because of Kicker', 'Lost Because of Kicker', 'Net Kicker Wins']])

            df_kfl['_szn_sort'] = pd.to_numeric(df_kfl['Season'], errors='coerce').fillna(0)
            df_kfl['_wk_sort'] = pd.to_numeric(df_kfl['Week'], errors='coerce').fillna(0)
            df_kfl = df_kfl.sort_values(['_szn_sort', '_wk_sort'], ascending=[False, False]).reset_index(drop=True)
            df_kfl['Actual Score'] = df_kfl.apply(lambda r: make_box_link(r['Actual Score'], r['Season'], r['Week'], r['Actual Winner']), axis=1)
            cols = ['Season', 'Week', 'Actual Winner', 'Actual Loser', 'Actual Score', 'Actual Margin', 'Winner Kicker', 'Loser Kicker', 'Kicker Diff', 'No-Kicker Score']
            render_html_table(df_kfl[cols])
        else:
            st.info("No kicker margin games found.")

    elif rec_type == "Biggest Positional Discrepancies (QB, D/ST, K)":
        st.write("### Biggest Positional Matchup Discrepancies (QB, D/ST, K)")
        st.write("Largest single-game head-to-head point differentials at the 'Onesie' positions (`QB`, `D/ST`, and `K`). Skill positions (`RB`/`WR`/`TE`) are excluded due to Flex slot variance.")
        _, _, _, df_one = get_kicker_margin_and_onesie_records(box_df, games, len(box_df))
        if not df_one.empty:
            pos_flt = st.radio("Position Filter:", ["All Onesie Positions (QB, D/ST, K)", "QB Only", "D/ST Only", "K Only"], horizontal=True, key="onesie_pos_flt")
            if pos_flt == "QB Only":
                sub_one = df_one[df_one['Pos'] == 'QB'].copy()
            elif pos_flt == "D/ST Only":
                sub_one = df_one[df_one['Pos'] == 'D/ST'].copy()
            elif pos_flt == "K Only":
                sub_one = df_one[df_one['Pos'] == 'K'].copy()
            else:
                sub_one = df_one.copy()
            sub_one = sub_one.sort_values(['Diff_Num', 'Season', 'Week'], ascending=[False, False, False]).reset_index(drop=True)
            sub_one = slice_top_n_with_ties(sub_one, 'Diff_Num', 25, round_digits=1)
            sub_one = apply_competition_rank(sub_one, 'Diff_Num', round_digits=1)
            sub_one['Positional Margin'] = sub_one.apply(lambda r: make_box_link(r['Positional Margin'], r['Season'], r['Week'], r['Advantage Team']), axis=1)
            cols = ['Rank', 'Pos', 'Positional Margin', 'Season', 'Week', 'Advantage Team', 'Advantage Player', 'Disadvantage Team', 'Disadvantage Player', 'Matchup Outcome']
            render_html_table(sub_one[cols], left_align_cols=['Matchup Outcome'])

    elif rec_type == "League-Wide Weekly Scoring Records":
        st.write("### League-Wide Weekly Scoring Records")
        lw_mode = st.radio(
            "Select League Metric:",
            [
                "Highest Scoring League Weeks (Combined Points)",
                "Lowest Scoring League Weeks (Combined Points)",
                "Tightest Bag Battles (#1 vs. #2 Scorer)",
                "Largest 1-to-12 Weekly Spreads (#1 vs. #12)",
                "Tightest 1-to-12 Weekly Spreads (#1 vs. #12)"
            ],
            horizontal=True,
            key="lw_scoring_rec_mode"
        )
        reg_lw = games[(games['Game_Type'] == 1) & (games['Actual_Points'] > 0)].copy()
        reg_lw['Season_Str'] = reg_lw['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        wk_rows = []
        for (s_str, w_num), grp in reg_lw.groupby(['Season_Str', 'Week_Num']):
            n_tm = len(grp)
            if n_tm < 10:
                continue
            ordered = grp.sort_values('Actual_Points', ascending=False).reset_index(drop=True)
            tot_pts = float(ordered['Actual_Points'].sum())
            avg_pts = tot_pts / n_tm
            p1_tm, p1_pts = str(ordered.iloc[0]['Team_Name']), float(ordered.iloc[0]['Actual_Points'])
            p2_tm, p2_pts = str(ordered.iloc[1]['Team_Name']), float(ordered.iloc[1]['Actual_Points'])
            plast_tm, plast_pts = str(ordered.iloc[-1]['Team_Name']), float(ordered.iloc[-1]['Actual_Points'])
            bag_margin = round(p1_pts - p2_pts, 2)
            spread_1_12 = round(p1_pts - plast_pts, 2)
            wk_rows.append({
                'Season': s_str,
                'Season_Int': int(s_str) if s_str.isdigit() else 0,
                'Week': int(w_num),
                'Teams': n_tm,
                'Tot_Num': tot_pts,
                'Combined League Pts': f"{tot_pts:,.1f}",
                'League Avg': f"{avg_pts:.1f}",
                '#1 Scorer (Bag)': make_box_link(f"{p1_tm} ({p1_pts:.1f})", s_str, w_num, p1_tm),
                '#2 Scorer': make_box_link(f"{p2_tm} ({p2_pts:.1f})", s_str, w_num, p2_tm),
                'Last Place Scorer': make_box_link(f"{plast_tm} ({plast_pts:.1f})", s_str, w_num, plast_tm),
                'Bag_Margin_Num': bag_margin,
                'Bag Margin (#1 vs #2)': f"{bag_margin:.2f}",
                'Spread_Num': spread_1_12,
                '1-to-12 Spread': f"{spread_1_12:.1f}"
            })
        if wk_rows:
            wk_df = pd.DataFrame(wk_rows)
            if lw_mode.startswith("Highest Scoring"):
                # Filter to 12-team era (2018+) for fair total comparison, or sort by Tot_Num
                sub = wk_df[wk_df['Teams'] == 12].sort_values(['Tot_Num', 'Season_Int'], ascending=[False, False]).reset_index(drop=True)
                sub = slice_top_n_with_ties(sub, 'Tot_Num', 20, round_digits=1)
                sub = apply_competition_rank(sub, 'Tot_Num', round_digits=1)
                render_html_table(sub[['Rank', 'Season', 'Week', 'Combined League Pts', 'League Avg', '#1 Scorer (Bag)', 'Last Place Scorer', '1-to-12 Spread']])
            elif lw_mode.startswith("Lowest Scoring"):
                sub = wk_df[wk_df['Teams'] == 12].sort_values(['Tot_Num', 'Season_Int'], ascending=[True, False]).reset_index(drop=True)
                sub = slice_top_n_with_ties(sub, 'Tot_Num', 20, round_digits=1)
                sub = apply_competition_rank(sub, 'Tot_Num', round_digits=1)
                render_html_table(sub[['Rank', 'Season', 'Week', 'Combined League Pts', 'League Avg', '#1 Scorer (Bag)', 'Last Place Scorer', '1-to-12 Spread']])
            elif lw_mode.startswith("Tightest Bag"):
                sub = wk_df[wk_df['Season_Int'] >= 2019].sort_values(['Bag_Margin_Num', 'Tot_Num'], ascending=[True, False]).reset_index(drop=True)
                sub = slice_top_n_with_ties(sub, 'Bag_Margin_Num', 20, round_digits=2)
                sub = apply_competition_rank(sub, 'Bag_Margin_Num', round_digits=2)
                render_html_table(sub[['Rank', 'Season', 'Week', '#1 Scorer (Bag)', '#2 Scorer', 'Bag Margin (#1 vs #2)', 'League Avg']])
            elif lw_mode.startswith("Largest 1-to-12"):
                sub = wk_df[wk_df['Teams'] == 12].sort_values(['Spread_Num', 'Season_Int'], ascending=[False, False]).reset_index(drop=True)
                sub = slice_top_n_with_ties(sub, 'Spread_Num', 20, round_digits=1)
                sub = apply_competition_rank(sub, 'Spread_Num', round_digits=1)
                render_html_table(sub[['Rank', 'Season', 'Week', '#1 Scorer (Bag)', 'Last Place Scorer', '1-to-12 Spread', 'League Avg']])
            else:
                sub = wk_df[wk_df['Teams'] == 12].sort_values(['Spread_Num', 'Season_Int'], ascending=[True, False]).reset_index(drop=True)
                sub = slice_top_n_with_ties(sub, 'Spread_Num', 20, round_digits=1)
                sub = apply_competition_rank(sub, 'Spread_Num', round_digits=1)
                render_html_table(sub[['Rank', 'Season', 'Week', '#1 Scorer (Bag)', 'Last Place Scorer', '1-to-12 Spread', 'League Avg']])

    elif rec_type == "Positional Scoring by Team (Season / All-Time)":
        st.write("### Positional Scoring by Team (True Position Breakdown)")
        st.write("Total starter points scored by each franchise broken down strictly by true player position (`QB`, `RB`, `WR`, `TE`, `D/ST`, `K`). Players started in the `RB/WR/TE` Flex slot are credited to their true position (`RB`, `WR`, or `TE`).")

        c1, c2, c3 = st.columns([1.1, 1.6, 2.3])
        with c1:
            pos_szn_sel = st.selectbox("Select Season:", ["2026"] + [s for s in seasons_list if str(s) != "2026"] + ["All-Time"], key="pos_tbl_szn")
        with c2:
            pos_gm_scope = st.radio("Game Scope:", ["Regular Season Only", "Regular Season + Playoffs"], horizontal=True, key="pos_tbl_scope")
        with c3:
            pos_disp_unit = st.radio("Display Format:", ["Total Points", "Points Per Game (PPG)", "Points Per Starter", "% Share of Team Points"], horizontal=True, key="pos_tbl_unit")

        slot_c = 'Slot' if 'Slot' in box_df.columns else ('Lineup_Slot' if 'Lineup_Slot' in box_df.columns else 'Position')
        pts_c = 'Actual_Points' if 'Actual_Points' in box_df.columns else 'Points'
        pos_c = 'Position' if 'Position' in box_df.columns else ('Pos' if 'Pos' in box_df.columns else slot_c)

        b_pos = box_df.copy()
        b_pos['Season_Str'] = b_pos['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        b_pos['Week_Num'] = pd.to_numeric(b_pos['Week'], errors='coerce').fillna(0).astype(int)
        b_pos['Team_Str'] = b_pos['Team_Name'].astype(str).str.strip()
        b_pos['Pts_Num'] = pd.to_numeric(b_pos[pts_c], errors='coerce').fillna(0.0)
        b_pos['Slot_Up'] = b_pos[slot_c].astype(str).str.strip().str.upper()

        def _map_true_pos(r):
            p = str(r[pos_c]).strip().upper()
            s = str(r['Slot_Up']).strip().upper()
            if p in ['K', 'PK'] or s in ['K', 'PK']: return 'K'
            if p in ['D/ST', 'DST', 'DEF', 'DP'] or s in ['D/ST', 'DST', 'DEF']: return 'D/ST'
            if p in ['QB', 'RB', 'WR', 'TE']: return p
            if s in ['QB', 'RB', 'WR', 'TE']: return s
            return p

        b_pos['True_Pos'] = b_pos.apply(_map_true_pos, axis=1)
        st_only = b_pos[~b_pos['Slot_Up'].isin(['BE', 'IR', 'BENCH', 'RES'])].copy()
        del b_pos

        allowed_gt = [1] if pos_gm_scope == "Regular Season Only" else [1, 2, 4]
        el_g_pos = games[games['Game_Type'].isin(allowed_gt) & (games['Team_Name'].str.upper() != 'CAM')][['Season', 'Week', 'Team_Name']].drop_duplicates()
        el_g_pos['Season_Str'] = el_g_pos['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
        el_g_pos['Week_Num'] = pd.to_numeric(el_g_pos['Week'], errors='coerce').fillna(0).astype(int)
        el_g_pos['Team_Str'] = el_g_pos['Team_Name'].astype(str).str.strip()

        if pos_szn_sel != "All-Time":
            st_only = st_only[st_only['Season_Str'] == str(pos_szn_sel)]
            el_g_pos = el_g_pos[el_g_pos['Season_Str'] == str(pos_szn_sel)]

        m_pos = pd.merge(st_only, el_g_pos[['Season_Str', 'Week_Num', 'Team_Str']], on=['Season_Str', 'Week_Num', 'Team_Str'], how='inner')
        gp_by_team = el_g_pos.groupby('Team_Str').size().to_dict()

        if not m_pos.empty:
            piv = m_pos.pivot_table(index='Team_Str', columns='True_Pos', values='Pts_Num', aggfunc='sum', fill_value=0.0)
            piv_cnt = m_pos.pivot_table(index='Team_Str', columns='True_Pos', values='Pts_Num', aggfunc='count', fill_value=0)
            pos_cols = ['QB', 'RB', 'WR', 'TE', 'D/ST', 'K']
            for pc in pos_cols:
                if pc not in piv.columns:
                    piv[pc] = 0.0
                if pc not in piv_cnt.columns:
                    piv_cnt[pc] = 0
            piv['Total'] = piv[pos_cols].sum(axis=1)
            piv = piv.sort_values('Total', ascending=False)

            out_pos_rows = []
            for tm_name, r_vals in piv.iterrows():
                gp_cnt = max(1, int(gp_by_team.get(tm_name, 1)))
                tot_v = float(r_vals['Total'])
                tot_starts = int(sum(int(piv_cnt.loc[tm_name, pc]) for pc in pos_cols)) if tm_name in piv_cnt.index else 0
                if pos_disp_unit == "Points Per Game (PPG)":
                    sort_v = tot_v / gp_cnt
                elif pos_disp_unit == "Points Per Starter":
                    sort_v = (tot_v / tot_starts) if tot_starts > 0 else 0.0
                else:
                    sort_v = tot_v
                row_d = {'Team': tm_name, 'GP': gp_cnt, 'Sort_Val': sort_v}
                for pc in pos_cols:
                    v = float(r_vals[pc])
                    c_st = int(piv_cnt.loc[tm_name, pc]) if tm_name in piv_cnt.index else 0
                    if pos_disp_unit == "Total Points":
                        row_d[pc] = f"{v:,.1f}"
                    elif pos_disp_unit == "Points Per Game (PPG)":
                        row_d[pc] = f"{v / gp_cnt:.1f}"
                    elif pos_disp_unit == "Points Per Starter":
                        row_d[pc] = f"{v / c_st:.1f}" if c_st > 0 else "-"
                    else:
                        row_d[pc] = f"{(v / tot_v * 100.0):.1f}%" if tot_v > 0 else "0.0%"
                row_d['RB Starts'] = int(piv_cnt.loc[tm_name, 'RB']) if tm_name in piv_cnt.index else 0
                row_d['WR Starts'] = int(piv_cnt.loc[tm_name, 'WR']) if tm_name in piv_cnt.index else 0
                row_d['TE Starts'] = int(piv_cnt.loc[tm_name, 'TE']) if tm_name in piv_cnt.index else 0
                row_d['Total Pts'] = f"{tot_v:,.1f}"
                row_d['PPG'] = f"{tot_v / gp_cnt:.1f}"
                out_pos_rows.append(row_d)

            pos_res_df = pd.DataFrame(out_pos_rows).sort_values('Sort_Val', ascending=False).reset_index(drop=True)
            pos_res_df = apply_competition_rank(pos_res_df, 'Sort_Val', round_digits=1)
            render_html_table(pos_res_df[['Rank', 'Team', 'GP', 'QB', 'RB', 'WR', 'TE', 'D/ST', 'K', 'RB Starts', 'WR Starts', 'TE Starts', 'Total Pts', 'PPG']])
        else:
            st.info("No positional scoring data found for the selected filter.")

# ================= TAB: PLAYOFF BRACKETS =================
elif active_tab == "Playoffs":
    po_view_mode = st.radio(
        "Playoffs View:",
        ["Playoff Brackets", "Playoff Machine", "Championships", "All-Time Playoff Record by Team"],
        horizontal=True,
        label_visibility="collapsed",
        key="po_tab_view_mode"
    )
    if st.query_params.get("view") != po_view_mode:
        st.query_params["view"] = po_view_mode
    if po_view_mode != "Playoff Machine" and "live" in st.query_params:
        del st.query_params["live"]
    st.write("---")

    if po_view_mode == "Playoff Machine":
        import playoff_machine
        playoff_machine.render_playoff_machine(games)

        # Compact Week 14 Playoff & Last Place Routes table (mobile-screenshot ready)
        _r26 = games[(games['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip() == '2026') & (games['Game_Type'] == 1)]
        _max_w26 = int(_r26['Week_Num'].max()) if not _r26.empty else 0
        if _max_w26 == 13:
            st.markdown("""
            <style>
              .w14-wrap { max-width: 680px; margin: 14px 0 6px 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; }
              .w14-hdr { font-size: 18px; font-weight: 800; margin: 0 0 2px 0; line-height: 1.2; }
              .w14-sub { font-size: 12.5px; color: #475569; font-weight: 600; margin: 0 0 8px 0; }
              .w14-games { font-size: 11.5px; background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 6px; padding: 6px 9px; margin-bottom: 8px; color: #334155; }
              .w14-tbl { width: 100%; border-collapse: collapse; font-size: 11.5px; line-height: 1.38; background: #ffffff; border: 1.5px solid #94a3b8; }
              .w14-tbl th { background: #0f172a; color: #ffffff; font-weight: 700; padding: 5px 6px; text-align: left; border: 1px solid #475569; white-space: nowrap; }
              .w14-tbl th.c, .w14-tbl td.c { text-align: center; }
              .w14-tbl th.r, .w14-tbl td.r { text-align: right; font-variant-numeric: tabular-nums; }
              .w14-tbl td { padding: 5px 6px; border: 1px solid #cbd5e1; vertical-align: top; }
              .w14-tbl tr:nth-child(even) td { background: #f8fafc; }
              .w14-tm { font-weight: 700; white-space: nowrap; }
              .w14-in { color: #166534; font-weight: 800; }
              .w14-out { color: #991b1b; font-weight: 700; }
              .w14-sec2 { margin-top: 14px; }
            </style>
            <div class="w14-wrap">
              <div class="w14-hdr">Week 14 Playoff Bubble Routes</div>
              <div class="w14-sub">3 Playoff Spots Remaining &nbsp;&middot;&nbsp; Clinched: Lukas (#1 Bye), David (#2 Bye), Keith</div>
              <div class="w14-games"><b>Key W14 Games:</b> Jack vs. Austin &middot; Keith vs. Brett &middot; Cav vs. Matt &middot; David vs. Sean &middot; Noah vs. Max</div>
              <table class="w14-tbl">
                <thead>
                  <tr>
                    <th>Team</th>
                    <th class="c">Rec</th>
                    <th class="r">PF</th>
                    <th class="c">Opp</th>
                    <th>IN</th>
                    <th>OUT</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td class="w14-tm">Jack</td>
                    <td class="c">7-6</td>
                    <td class="r">1503.9</td>
                    <td class="c">Austin</td>
                    <td><span class="w14-in">Win</span><br><b>OR</b> Brett L<br><b>OR</b> stays within 108.6 of Matt</td>
                    <td>Loss + Brett W + Matt W by 108.6+</td>
                  </tr>
                  <tr>
                    <td class="w14-tm">Austin</td>
                    <td class="c">7-6</td>
                    <td class="r">1406.7</td>
                    <td class="c">Jack</td>
                    <td><span class="w14-in">Win</span><br><b>OR</b> stays ahead of Matt (11.4) &amp; Sean (36.2)<br><b>OR</b> Brett L + at most one passes him</td>
                    <td>Loss + Brett W + Matt (+11.4) passes<br><b>OR</b> Loss + Brett W + Sean (+36.2) passes<br><b>OR</b> Loss + Brett L + both pass</td>
                  </tr>
                  <tr>
                    <td class="w14-tm">Brett</td>
                    <td class="c">7-6</td>
                    <td class="r">1232.2</td>
                    <td class="c">Keith</td>
                    <td><span class="w14-in">Win</span><br><b>OR</b> Loss + Matt L + Sean L + Noah L<br><b>OR</b> Loss + Matt L + Sean L + beats Noah by 55.3+</td>
                    <td>Loss + Matt W<br><b>OR</b> Loss + Sean W<br><b>OR</b> Loss + Noah W within 55.3</td>
                  </tr>
                  <tr>
                    <td class="w14-tm">Matt</td>
                    <td class="c">6-7</td>
                    <td class="r">1395.3</td>
                    <td class="c">Cav</td>
                    <td>Win + Brett L <i>(unless Austin stays ahead &amp; Sean wins by 24.8+)</i><br><b>OR</b> Win + Austin L (+11.4) &amp; holds Sean (24.8)</td>
                    <td><span class="w14-out">Loss</span><br><b>OR</b> Brett W + Austin W<br><b>OR</b> loses PF tiebreakers</td>
                  </tr>
                  <tr>
                    <td class="w14-tm">Sean</td>
                    <td class="c">6-7</td>
                    <td class="r">1370.4</td>
                    <td class="c">David</td>
                    <td>Win + Brett L + Matt L <i>(hold Noah by 82.9)</i><br><b>OR</b> Win + Brett L + beats Matt by 24.8+<br><b>OR</b> Win + Austin L (+36.2) &amp; passes Matt (+24.8)</td>
                    <td><span class="w14-out">Loss</span><br><b>OR</b> Brett W + Austin W<br><b>OR</b> fails to pass Matt/Austin</td>
                  </tr>
                  <tr>
                    <td class="w14-tm">Noah</td>
                    <td class="c">6-7</td>
                    <td class="r">1287.5</td>
                    <td class="c">Max</td>
                    <td>Win + Brett L (within 55.3) + Matt L + Sean L<br><b>OR</b> Win + Brett L (within 55.3) + Matt L + beats Sean by 82.9+</td>
                    <td><span class="w14-out">Loss</span><br><b>OR</b> Brett W<br><b>OR</b> Matt W<br><b>OR</b> Sean W within 82.9</td>
                  </tr>
                </tbody>
              </table>

              <div class="w14-sec2">
                <div class="w14-hdr" style="font-size:15px;">Last Place Game Routes</div>
                <div class="w14-sub">#11 Seed vs. Eli (#12 Locked at 2-11)</div>
                <table class="w14-tbl">
                  <thead>
                    <tr>
                      <th>Team</th>
                      <th class="c">Rec</th>
                      <th class="r">PF</th>
                      <th class="c">Opp</th>
                      <th>SAFE</th>
                      <th>IN LAST PLACE GAME</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td class="w14-tm">Cav</td>
                      <td class="c">4-9</td>
                      <td class="r">1304.5</td>
                      <td class="c">Matt</td>
                      <td><span class="w14-in">Win</span><br><b>OR</b> Max L<br><b>OR</b> stays within 64.9 of Max</td>
                      <td>Loss + Max W<br><b>OR</b> same result + Max wins PF by 64.9+</td>
                    </tr>
                    <tr>
                      <td class="w14-tm">Max</td>
                      <td class="c">4-9</td>
                      <td class="r">1239.6</td>
                      <td class="c">Noah</td>
                      <td><span class="w14-in">Win + Cav L</span><br><b>OR</b> same result + beats Cav by 64.9+</td>
                      <td>Loss + Cav W<br><b>OR</b> same result without +64.9 PF</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
            """, unsafe_allow_html=True)

    elif po_view_mode == "Championships":
        st.markdown("### DFFL Championship Finals History")
        _all_po = games[games['Game_Type'] == 2].copy()
        if _all_po.empty:
            st.info("No championship games recorded yet.")
        else:
            _pr = _all_po['Playoff_Round'].astype(str).str.strip().str.lower()
            _fn_all = _all_po[_pr.str.contains('final|champ') & ~_pr.str.contains('quarter|semi')].copy()
            # Precompute seeds and weekly bag winners (2019+) per season
            _szn_seed_lkp = {}
            for _ss, _rgrp in games[games['Game_Type'] == 1].groupby('Season'):
                _ss_c = str(_ss).replace('.0', '').strip()
                _st = _rgrp.groupby('Team_Name').agg(W=('W', 'sum'), L=('L', 'sum'), T=('T', 'sum'), PF=('Actual_Points', 'sum')).reset_index()
                _st['GP'] = _st['W'] + _st['L'] + _st['T']
                _st['WP'] = (_st['W'] / _st['GP']).fillna(0.0)
                _st = _st.sort_values(['WP', 'PF'], ascending=[False, False]).reset_index(drop=True)
                for _si, _sr in _st.iterrows():
                    _szn_seed_lkp[(_ss_c, str(_sr['Team_Name']).strip())] = _si + 1

            _all_bag_lkp = {}
            _all_pos_pts = games[games['Actual_Points'] > 0].copy()
            _all_pos_pts['S_C'] = _all_pos_pts['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip()
            _all_pos_pts['W_I'] = pd.to_numeric(_all_pos_pts['Week_Num'], errors='coerce').fillna(0).astype(int)
            for (_sc, _wi), _wg in _all_pos_pts.groupby(['S_C', 'W_I']):
                if _sc.isdigit() and int(_sc) >= 2019:
                    _mx = float(_wg['Actual_Points'].max())
                    _all_bag_lkp[(_sc, int(_wi))] = set(_wg[_wg['Actual_Points'] >= _mx - 1e-6]['Team_Name'].astype(str).str.strip())

            _champ_rows = []
            _seen_szn = set()
            for _, _fr in _fn_all.sort_values(['Season_Num', 'Week_Num'], ascending=[False, False]).iterrows():
                _sc = str(_fr['Season']).replace('.0', '').strip()
                if _sc in _seen_szn:
                    continue
                _t1 = str(_fr['Team_Name']).strip()
                _t2 = str(_fr['Opponent_Team_Name']).strip()
                if not _t1 or not _t2 or _t2.upper() == 'BYE':
                    continue
                _seen_szn.add(_sc)
                _wk_i = int(pd.to_numeric(_fr['Week_Num'], errors='coerce') or 0)
                _p1 = float(_fr['Actual_Points'])
                _p2 = float(_fr['Opp_Points'])
                if _p2 > _p1:
                    _t1, _t2, _p1, _p2 = _t2, _t1, _p2, _p1
                _s1 = _szn_seed_lkp.get((_sc, _t1))
                _s2 = _szn_seed_lkp.get((_sc, _t2))
                _bset = _all_bag_lkp.get((_sc, _wk_i), set())
                _b1 = " 💰" if _t1 in _bset else ""
                _b2 = " 💰" if _t2 in _bset else ""
                _champ_rows.append({
                    'Season': _sc,
                    'Week': _wk_i,
                    'Champion': f"🏆 {_t1}" + (f" (#{_s1})" if _s1 else ""),
                    'Champ Score': make_box_link(f"{_p1:.1f}", _sc, _wk_i, _t1) + _b1,
                    'Runner-Up': f"{_t2}" + (f" (#{_s2})" if _s2 else ""),
                    'Runner-Up Score': make_box_link(f"{_p2:.1f}", _sc, _wk_i, _t2) + _b2,
                    'Margin': f"{abs(_p1 - _p2):.1f}",
                    'Champ Top Scorer': game_top_map.get((_sc, _wk_i, _t1), ""),
                    'Runner-Up Top Scorer': game_top_map.get((_sc, _wk_i, _t2), ""),
                })
            if _champ_rows:
                hl_ch = lambda r: ['font-weight: 700;' if c in ('Champion', 'Champ Score') else '' for c in r.index]
                render_html_table(pd.DataFrame(_champ_rows), highlight_fn=hl_ch)
            else:
                st.info("No championship games recorded yet.")

    elif po_view_mode == "Playoff Brackets":
        c_po1, c_po2 = st.columns([1.5, 3.5])
        with c_po1:
            po_szn = st.selectbox("Select Season", seasons_list, key="po_bracket_szn")
        szn_clean = str(po_szn).replace('.0', '').strip()

        # Compute Regular Season seeds for this season
        reg_s = games[(games['Season'] == szn_clean) & (games['Game_Type'] == 1)].copy()
        seed_map = {}
        rec_map = {}
        stnd_po = pd.DataFrame()
        if not reg_s.empty:
            stnd_po = reg_s.groupby('Team_Name').agg(
                W=('W', 'sum'), L=('L', 'sum'), T=('T', 'sum'), PF=('Actual_Points', 'sum')
            ).reset_index()
            stnd_po['GP'] = stnd_po['W'] + stnd_po['L'] + stnd_po['T']
            stnd_po['WP'] = (stnd_po['W'] / stnd_po['GP']).fillna(0.0)
            stnd_po = stnd_po.sort_values(['WP', 'PF'], ascending=[False, False]).reset_index(drop=True)
            for idx_s, r_s in stnd_po.iterrows():
                tm_n = str(r_s['Team_Name']).strip()
                seed_map[tm_n] = idx_s + 1
                rec_map[tm_n] = f"{int(r_s['W'])}-{int(r_s['L'])}" + (f"-{int(r_s['T'])}" if r_s['T'] > 0 else "")

        # Override with official RS_Rank if available in rs_ranks_df
        if not rs_ranks_df.empty and 'Team_Name' in rs_ranks_df.columns:
            sub_rs = rs_ranks_df[rs_ranks_df['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip() == szn_clean]
            for _, r_rs in sub_rs.iterrows():
                if pd.notnull(r_rs['RS_Rank']):
                    seed_map[str(r_rs['Team_Name']).strip()] = int(float(r_rs['RS_Rank']))

        po_games = games[(games['Season'] == szn_clean) & (games['Game_Type'] == 2)].copy()
        cons_games = games[(games['Season'] == szn_clean) & (games['Game_Type'] == 3)].copy()
        lpg_games = games[(games['Season'] == szn_clean) & (games['Game_Type'] == 5)].copy()

        bracket_css = '''
        <style>
        .dffl-brk-grid {
            display: flex;
            flex-direction: row;
            gap: 28px;
            align-items: stretch;
            justify-content: flex-start;
            overflow-x: auto;
            padding: 12px 4px 20px 4px;
        }
        .dffl-brk-col {
            min-width: 265px;
            flex: 1;
            display: flex;
            flex-direction: column;
            justify-content: space-around;
            gap: 16px;
        }
        .dffl-brk-hdr {
            text-align: center;
            font-size: 13px;
            font-weight: 800;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: #334155;
            background: #f1f5f9;
            border: 1px solid #cbd5e1;
            border-radius: 6px;
            padding: 7px 10px;
            margin-bottom: 4px;
        }
        .dffl-match-card {
            background: #ffffff;
            border: 1px solid #cbd5e1;
            border-radius: 8px;
            box-shadow: 0 1px 3px rgba(15, 23, 42, 0.06);
            overflow: hidden;
        }
        .dffl-match-sub {
            font-size: 11px;
            font-weight: 700;
            color: #64748b;
            background: #f8fafc;
            padding: 4px 10px;
            border-bottom: 1px solid #e2e8f0;
            text-transform: uppercase;
        }
        .dffl-team-row {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 8px 12px;
            font-size: 14px;
            border-bottom: 1px solid #f1f5f9;
        }
        .dffl-team-row:last-child {
            border-bottom: none;
        }
        .dffl-team-win {
            background-color: #f0fdf4;
            font-weight: 700;
            color: #0f172a;
        }
        .dffl-team-loss {
            color: #64748b;
        }
        .dffl-seed-badge {
            display: inline-block;
            min-width: 22px;
            text-align: center;
            font-size: 11.5px;
            font-weight: 700;
            color: #475569;
            background: #e2e8f0;
            border-radius: 4px;
            padding: 1px 5px;
            margin-right: 7px;
        }
        .dffl-bye-card {
            background: #f8fafc;
            border: 1px dashed #94a3b8;
            border-radius: 8px;
            padding: 10px 12px;
        }
        .dffl-champ-banner {
            background: linear-gradient(135deg, #fef9c3 0%, #fde68a 100%);
            border: 2px solid #eab308;
            border-radius: 10px;
            padding: 14px 18px;
            text-align: center;
            margin-top: 8px;
            box-shadow: 0 2px 6px rgba(234, 179, 8, 0.15);
        }
        </style>
        '''
        st.markdown(bracket_css, unsafe_allow_html=True)

        def _dedup_round_games(df_sub):
            seen = set()
            out = []
            for _, r in df_sub.sort_values('Week_Num').iterrows():
                t1 = str(r['Team_Name']).strip()
                t2 = str(r['Opponent_Team_Name']).strip()
                if not t1 or not t2 or t2.upper() == 'BYE':
                    continue
                pk = (int(r['Week_Num']), tuple(sorted([t1, t2])))
                if pk in seen:
                    continue
                seen.add(pk)
                p1 = float(r['Actual_Points'])
                p2 = float(r['Opp_Points'])
                s1 = seed_map.get(t1, 99)
                s2 = seed_map.get(t2, 99)
                # Put better (lower number) seed on top
                if s2 < s1:
                    t1, t2 = t2, t1
                    p1, p2 = p2, p1
                    s1, s2 = s2, s1
                out.append({
                    'wk': int(r['Week_Num']),
                    't1': t1, 'p1': p1, 's1': s1,
                    't2': t2, 'p2': p2, 's2': s2,
                    'win': t1 if p1 > p2 else (t2 if p2 > p1 else '')
                })
            return sorted(out, key=lambda x: min(x['s1'], x['s2']))

        # Compute weekly bag winners (2019+) & per-team scores across ALL games in this season
        _po_bag_era = szn_clean.isdigit() and int(szn_clean) >= 2019
        _szn_all_g = games[(games['Season'] == szn_clean) & (games['Actual_Points'] > 0)].copy()
        _wk_bag_winners = {}  # wk_int -> list of (team_name, score)
        _wk_team_score = {}   # (wk_int, team_name) -> score
        if not _szn_all_g.empty:
            _szn_all_g['Wk_I'] = pd.to_numeric(_szn_all_g['Week_Num'], errors='coerce').fillna(0).astype(int)
            for _w_i, _wgrp in _szn_all_g.groupby('Wk_I'):
                for _, _wr in _wgrp.iterrows():
                    _wk_team_score[(int(_w_i), str(_wr['Team_Name']).strip())] = float(_wr['Actual_Points'])
                if _po_bag_era:
                    _mx = float(_wgrp['Actual_Points'].max())
                    _winners = _wgrp[_wgrp['Actual_Points'] >= _mx - 1e-6]
                    _wk_bag_winners[int(_w_i)] = [
                        (str(r['Team_Name']).strip(), float(r['Actual_Points']))
                        for _, r in _winners.drop_duplicates(subset=['Team_Name']).iterrows()
                    ]

        def _is_bag_win(wk_i, tm_name):
            if not _po_bag_era:
                return False
            return any(t == tm_name for t, _ in _wk_bag_winners.get(int(wk_i), []))

        def _render_card_html(m, subtitle=""):
            sub_html = f'<div class="dffl-match-sub">{subtitle} &bull; Week {m["wk"]}</div>' if subtitle else f'<div class="dffl-match-sub">Week {m["wk"]}</div>'
            c1_cls = "dffl-team-row dffl-team-win" if m['win'] == m['t1'] else "dffl-team-row dffl-team-loss"
            c2_cls = "dffl-team-row dffl-team-win" if m['win'] == m['t2'] else "dffl-team-row dffl-team-loss"
            s1_lbl = f'<span class="dffl-seed-badge">#{m["s1"]}</span>' if m['s1'] < 99 else ''
            s2_lbl = f'<span class="dffl-seed-badge">#{m["s2"]}</span>' if m['s2'] < 99 else ''
            b1_em = " 💰" if _is_bag_win(m['wk'], m['t1']) else ""
            b2_em = " 💰" if _is_bag_win(m['wk'], m['t2']) else ""
            p1_lnk = make_box_link(f"{m['p1']:.1f}", szn_clean, m['wk'], m['t1']) + b1_em
            p2_lnk = make_box_link(f"{m['p2']:.1f}", szn_clean, m['wk'], m['t2']) + b2_em
            return (
                f'<div class="dffl-match-card">{sub_html}'
                f'<div class="{c1_cls}"><span>{s1_lbl}{m["t1"]}</span><span>{p1_lnk}</span></div>'
                f'<div class="{c2_cls}"><span>{s2_lbl}{m["t2"]}</span><span>{p2_lnk}</span></div>'
                f'</div>'
            )

        if not po_games.empty:
            r_str = po_games['Playoff_Round'].astype(str).str.strip().str.lower()
            qf_df = po_games[r_str.str.contains('quarter')]
            sf_df = po_games[r_str.str.contains('semi')]
            fn_df = po_games[r_str.str.contains('final|champ') & ~r_str.str.contains('quarter|semi')]

            qf_list = _dedup_round_games(qf_df)
            sf_list = _dedup_round_games(sf_df)
            fn_list = _dedup_round_games(fn_df)

            bye_teams = sorted([tm for tm, sd in seed_map.items() if sd in (1, 2)], key=lambda x: seed_map[x])
            _po_rendered_by_wk = {}  # wk_int -> set of team names still in championship bracket
            _round_weeks = []        # list of (round_label, wk_int)

            st.markdown(f"### {szn_clean} Championship Playoff Bracket")

            cols_html = []

            def _non_po_bag_card(rwk):
                if not _po_bag_era:
                    return ""
                _in_brk = _po_rendered_by_wk.get(rwk, set())
                _ext = [(t, p) for t, p in _wk_bag_winners.get(rwk, []) if t not in _in_brk]
                if not _ext:
                    return ""
                _rows_h = "".join([
                    f'<div class="dffl-team-row" style="padding: 6px 10px; font-weight:700;">'
                    f'<span>{_btm}</span><span>{make_box_link(f"{_bpts:.1f}", szn_clean, rwk, _btm)} 💰</span></div>'
                    for _btm, _bpts in _ext
                ])
                return (
                    f'<div class="dffl-match-card" style="border-color: #eab308;">'
                    f'<div class="dffl-match-sub" style="background:#fefce8; color:#854d0e;">💰 Non-Playoff Bag &bull; Week {rwk}</div>'
                    f'{_rows_h}</div>'
                )

            # Column 1: Quarterfinals (if 6-team playoff era)
            if qf_list:
                _qf_wk = int(qf_list[0]['wk'])
                _round_weeks.append(("Quarterfinals", _qf_wk))
                _po_rendered_by_wk.setdefault(_qf_wk, set())
                qf_cards = []
                if len(bye_teams) >= 1:
                    t_b1 = bye_teams[0]
                    _po_rendered_by_wk[_qf_wk].add(t_b1)
                    _b1_pts = _wk_team_score.get((_qf_wk, t_b1))
                    _b1_em = " 💰" if _is_bag_win(_qf_wk, t_b1) else ""
                    _b1_right = (make_box_link(f"{_b1_pts:.1f}", szn_clean, _qf_wk, t_b1) + _b1_em) if _b1_pts is not None else '<span style="color:#16a34a;">BYE</span>'
                    qf_cards.append(
                        f'<div class="dffl-bye-card"><div class="dffl-match-sub">First-Round Bye &bull; Week {_qf_wk}</div>'
                        f'<div class="dffl-team-row" style="border:none; padding: 6px 4px; font-weight:700;">'
                        f'<span><span class="dffl-seed-badge">#1</span>{t_b1} ({rec_map.get(t_b1, "")})</span><span>{_b1_right}</span></div></div>'
                    )
                for idx_q, mq in enumerate(qf_list):
                    _po_rendered_by_wk[_qf_wk].update([mq['t1'], mq['t2']])
                    qf_cards.append(_render_card_html(mq, f"Quarterfinal {idx_q + 1}"))
                if len(bye_teams) >= 2:
                    t_b2 = bye_teams[1]
                    _po_rendered_by_wk[_qf_wk].add(t_b2)
                    _b2_pts = _wk_team_score.get((_qf_wk, t_b2))
                    _b2_em = " 💰" if _is_bag_win(_qf_wk, t_b2) else ""
                    _b2_right = (make_box_link(f"{_b2_pts:.1f}", szn_clean, _qf_wk, t_b2) + _b2_em) if _b2_pts is not None else '<span style="color:#16a34a;">BYE</span>'
                    qf_cards.append(
                        f'<div class="dffl-bye-card"><div class="dffl-match-sub">First-Round Bye &bull; Week {_qf_wk}</div>'
                        f'<div class="dffl-team-row" style="border:none; padding: 6px 4px; font-weight:700;">'
                        f'<span><span class="dffl-seed-badge">#2</span>{t_b2} ({rec_map.get(t_b2, "")})</span><span>{_b2_right}</span></div></div>'
                    )
                _qf_bag_c = _non_po_bag_card(_qf_wk)
                if _qf_bag_c:
                    qf_cards.append(_qf_bag_c)
                cols_html.append(f'<div class="dffl-brk-col"><div class="dffl-brk-hdr">Quarterfinals</div>{"".join(qf_cards)}</div>')

            # Column 2: Semifinals
            if sf_list:
                _sf_wk = int(sf_list[0]['wk'])
                _round_weeks.append(("Semifinals", _sf_wk))
                _po_rendered_by_wk.setdefault(_sf_wk, set())
                sf_cards = []
                for idx_s, ms in enumerate(sf_list):
                    _po_rendered_by_wk[_sf_wk].update([ms['t1'], ms['t2']])
                    sf_cards.append(_render_card_html(ms, f"Semifinal {idx_s + 1}"))
                _sf_bag_c = _non_po_bag_card(_sf_wk)
                if _sf_bag_c:
                    sf_cards.append(_sf_bag_c)
                cols_html.append(f'<div class="dffl-brk-col"><div class="dffl-brk-hdr">Semifinals</div>{"".join(sf_cards)}</div>')
            elif qf_list and len(bye_teams) >= 2:
                _sf_wk_p = int(qf_list[0]['wk']) + 1
                _w45 = next((q['win'] for q in qf_list if {q['s1'], q['s2']} == {4, 5}), '')
                _w36 = next((q['win'] for q in qf_list if {q['s1'], q['s2']} == {3, 6}), '')
                def _tbd_row(tm_nm, placeholder):
                    if tm_nm:
                        sd = seed_map.get(tm_nm, 99)
                        sb = f'<span class="dffl-seed-badge">#{sd}</span>' if sd < 99 else ''
                        return f'<div class="dffl-team-row"><span>{sb}<b>{tm_nm}</b> ({rec_map.get(tm_nm, "")})</span><span style="color:#64748b;">TBD</span></div>'
                    return f'<div class="dffl-team-row" style="color:#64748b; font-style:italic;"><span>{placeholder}</span><span>TBD</span></div>'
                _sf1_h = f'<div class="dffl-match-card"><div class="dffl-match-sub">Semifinal 1 &bull; Week {_sf_wk_p}</div>{_tbd_row(bye_teams[0], "#1 Seed")}{_tbd_row(_w45, "Winner of #4 vs #5")}</div>'
                _sf2_h = f'<div class="dffl-match-card"><div class="dffl-match-sub">Semifinal 2 &bull; Week {_sf_wk_p}</div>{_tbd_row(bye_teams[1], "#2 Seed")}{_tbd_row(_w36, "Winner of #3 vs #6")}</div>'
                cols_html.append(f'<div class="dffl-brk-col"><div class="dffl-brk-hdr">Semifinals</div>{_sf1_h}{_sf2_h}</div>')

            # Column 3: Finals + Champion Banner
            if fn_list:
                _fn_wk = int(fn_list[0]['wk'])
                _round_weeks.append(("Championship Finals", _fn_wk))
                _po_rendered_by_wk.setdefault(_fn_wk, set())
                fn_cards = []
                for mf in fn_list:
                    _po_rendered_by_wk[_fn_wk].update([mf['t1'], mf['t2']])
                    fn_cards.append(_render_card_html(mf, "League Championship"))
                champ_tm = fn_list[0]['win']
                champ_sd = seed_map.get(champ_tm, "")
                sd_str = f" (#{champ_sd} Seed)" if champ_sd and champ_sd < 99 else ""
                if champ_tm:
                    fn_cards.append(
                        f'<div class="dffl-champ-banner">'
                        f'<div style="font-size:12px; font-weight:800; color:#854d0e; text-transform:uppercase; letter-spacing:0.08em;">{szn_clean} DFFL Champion</div>'
                        f'<div style="font-size:22px; font-weight:900; color:#111827; margin-top:4px;">🏆 {champ_tm}{sd_str}</div>'
                        f'</div>'
                    )
                _fn_bag_c = _non_po_bag_card(_fn_wk)
                if _fn_bag_c:
                    fn_cards.append(_fn_bag_c)
                cols_html.append(f'<div class="dffl-brk-col"><div class="dffl-brk-hdr">Championship Finals</div>{"".join(fn_cards)}</div>')
            elif qf_list:
                _fn_wk_p = (int(sf_list[0]['wk']) + 1) if sf_list else (int(qf_list[0]['wk']) + 2)
                _fn_p = (
                    f'<div class="dffl-match-card"><div class="dffl-match-sub">League Championship &bull; Week {_fn_wk_p}</div>'
                    f'<div class="dffl-team-row" style="color:#64748b; font-style:italic;"><span>Semifinal 1 Winner</span><span>TBD</span></div>'
                    f'<div class="dffl-team-row" style="color:#64748b; font-style:italic;"><span>Semifinal 2 Winner</span><span>TBD</span></div></div>'
                )
                cols_html.append(f'<div class="dffl-brk-col"><div class="dffl-brk-hdr">Championship Finals</div>{_fn_p}</div>')

            st.markdown(f'<div class="dffl-brk-grid">{"".join(cols_html)}</div>', unsafe_allow_html=True)

            # Only show Last Place Game for 2026+ (no historical consolation/placement games)
            if szn_clean.isdigit() and int(szn_clean) >= 2026:
                _shown_lpg = _render_lpg_tracker(games, szn_clean, box_link_fn=make_box_link, max_width="780px", title_prefix="####")
                if not _shown_lpg and not cons_games.empty:
                    cons_list = _dedup_round_games(cons_games)
                    lpg_played = [mc for mc in cons_list if {mc['s1'], mc['s2']} == {11, 12}]
                    if lpg_played:
                        st.markdown("#### Last Place Bowl (#11 vs. #12)")
                        c_cards = [_render_card_html(mc, "Last Place Game") for mc in lpg_played]
                        st.markdown(f'<div style="max-width: 340px; margin-top: 10px;">{"".join(c_cards)}</div>', unsafe_allow_html=True)

        else:
            # Active season (e.g. 2026) where playoffs haven't started yet -> Projected Playoff Bracket
            max_w_reg = int(reg_s['Week_Num'].max()) if not reg_s.empty else 1
            st.markdown(f"### {szn_clean} Projected Playoff Bracket (Through Week {max_w_reg})")
            st.caption("If the regular season ended today: Seeds `#1` and `#2` earn First-Round Byes; `#3` hosts `#6` and `#4` hosts `#5` in the Quarterfinals (Week 15). Seeds `#11` and `#12` meet in the Last Place Game.")

            if len(stnd_po) >= 6:
                s_tms = stnd_po['Team_Name'].astype(str).str.strip().tolist()
                _clinch_sfx_map = {}
                try:
                    _proj_reg_all = games[
                        (games['Season'].astype(str).str.replace(r'\.0$', '', regex=True).str.strip() == szn_clean) &
                        (games['Game_Type'] == 1)
                    ]
                    _proj_recs = _proj_reg_all[['Week_Num', 'Team_Name', 'Opponent_Team_Name', 'Actual_Points', 'Opp_Points', 'W', 'L', 'T']].to_dict('records')
                    _proj_odds_df, _ = odds_engine.run_playoff_odds_simulation_cached(
                        szn_clean, max_w_reg, _proj_recs, div_groups=None, n_wl_scenarios=5000, n_score_passes=10
                    )
                    if not _proj_odds_df.empty:
                        for _, _or in _proj_odds_df.iterrows():
                            _tn = str(_or['Team']).strip()
                            if str(_or.get('Bye ML', '')).strip() == 'CLINCHED':
                                _clinch_sfx_map[_tn] = '**'
                            elif str(_or.get('Playoff ML', '')).strip() == 'CLINCHED':
                                _clinch_sfx_map[_tn] = '*'
                except Exception:
                    pass

                def _proj_row(sd_num):
                    tm_n = s_tms[sd_num - 1]
                    pf_v = float(stnd_po.iloc[sd_num - 1]['PF'])
                    sfx = _clinch_sfx_map.get(tm_n, '')
                    return f'<div class="dffl-team-row"><span><span class="dffl-seed-badge">#{sd_num}</span><b>{tm_n}{sfx}</b> ({rec_map.get(tm_n, "")})</span><span style="color:#475569; font-size:12.5px;">{pf_v:.1f} PF</span></div>'

                col1_html = (
                    f'<div class="dffl-brk-col"><div class="dffl-brk-hdr">Quarterfinals (Week 15)</div>'
                    f'<div class="dffl-bye-card"><div class="dffl-match-sub">First-Round Bye</div>{_proj_row(1)}</div>'
                    f'<div class="dffl-match-card"><div class="dffl-match-sub">Quarterfinal A (#4 vs #5)</div>{_proj_row(4)}{_proj_row(5)}</div>'
                    f'<div class="dffl-match-card"><div class="dffl-match-sub">Quarterfinal B (#3 vs #6)</div>{_proj_row(3)}{_proj_row(6)}</div>'
                    f'<div class="dffl-bye-card"><div class="dffl-match-sub">First-Round Bye</div>{_proj_row(2)}</div>'
                    f'</div>'
                )
                col2_html = (
                    f'<div class="dffl-brk-col"><div class="dffl-brk-hdr">Semifinals (Week 16)</div>'
                    f'<div class="dffl-match-card"><div class="dffl-match-sub">Semifinal 1</div>{_proj_row(1)}<div class="dffl-team-row" style="color:#64748b; font-style:italic;"><span>Winner of #4 vs #5</span><span>TBD</span></div></div>'
                    f'<div class="dffl-match-card"><div class="dffl-match-sub">Semifinal 2</div>{_proj_row(2)}<div class="dffl-team-row" style="color:#64748b; font-style:italic;"><span>Winner of #3 vs #6</span><span>TBD</span></div></div>'
                    f'</div>'
                )
                col3_html = (
                    f'<div class="dffl-brk-col"><div class="dffl-brk-hdr">Championship (Week 17)</div>'
                    f'<div class="dffl-match-card"><div class="dffl-match-sub">DFFL Finals</div>'
                    f'<div class="dffl-team-row" style="color:#64748b; font-style:italic;"><span>Semifinal 1 Winner</span><span>TBD</span></div>'
                    f'<div class="dffl-team-row" style="color:#64748b; font-style:italic;"><span>Semifinal 2 Winner</span><span>TBD</span></div>'
                    f'</div></div>'
                )
                st.markdown(f'<div class="dffl-brk-grid">{col1_html}{col2_html}{col3_html}</div>', unsafe_allow_html=True)
                if _clinch_sfx_map:
                    st.caption("`**` Clinched First-Round Bye  ·  `*` Clinched Playoffs")

                if len(s_tms) >= 12:
                    st.markdown("#### Projected Last Place Bowl (#11 vs. #12)")
                    lpg_html = f'<div style="max-width: 340px;"><div class="dffl-match-card"><div class="dffl-match-sub">Last Place Game</div>{_proj_row(11)}{_proj_row(12)}</div></div>'
                    st.markdown(lpg_html, unsafe_allow_html=True)


    else:
        st.markdown("### All-Time Playoff Record by Team")
        po_teams_clean = [t for t in teams if str(t).strip().upper() != "CAM"]
        po_rows = []
        for t in po_teams_clean:
            apps, byes = 0, 0
            if not rs_ranks_df.empty and "Team_Name" in rs_ranks_df.columns:
                for _, r in rs_ranks_df[rs_ranks_df["Team_Name"] == t].iterrows():
                    szn = str(r["Season"]).strip()
                    if szn.isdigit() and szn in completed_playoff_seasons:
                        s_int, rk = int(szn), float(r["RS_Rank"])
                        if pd.notnull(rk):
                            if (s_int == 2017 and rk <= 4) or (s_int > 2017 and rk <= 6): apps += 1
                            if s_int >= 2018 and rk <= 2: byes += 1
            pg = games[(games["Team_Name"] == t) & (games["Game_Type"] == 2)]
            r_str = pg["Playoff_Round"].astype(str).str.strip().str.lower()
            qf, sf, f_gm = pg[r_str.str.contains("quarter")], pg[r_str.str.contains("semi")], pg[r_str.str.contains("final|champ") & ~r_str.str.contains("quarter|semi")]
            po_rows.append({
                "Team": t,
                "Appearances": apps,
                "Byes": byes,
                "Total_W": int(qf["W"].sum() + sf["W"].sum() + f_gm["W"].sum()),
                "Total_L": int(qf["L"].sum() + sf["L"].sum() + f_gm["L"].sum()),
                "QF_W": int(qf["W"].sum()), "QF_L": int(qf["L"].sum()),
                "SF_W": int(sf["W"].sum()), "SF_L": int(sf["L"].sum()),
                "F_W": int(f_gm["W"].sum()), "F_L": int(f_gm["L"].sum())
            })
        df_po = pd.DataFrame(po_rows).sort_values(["F_W", "Appearances", "Total_W", "Byes"], ascending=[False, False, False, False])
        po_html = (
            '<table style="width: 100%; border-collapse: collapse; text-align: center;"><thead>'
            '<tr><th rowspan="2" style="border: 1px solid #cbd5e1; background:#f8fafc; padding:8px;">Team</th>'
            '<th rowspan="2" style="border: 1px solid #cbd5e1; background:#f8fafc; padding:8px;">Playoff Appearances</th>'
            '<th rowspan="2" style="border: 1px solid #cbd5e1; background:#f8fafc; padding:8px;">Byes</th>'
            '<th colspan="2" style="border: 1px solid #cbd5e1; background:#f8fafc; padding:8px;">Total Postseason</th>'
            '<th colspan="2" style="border: 1px solid #cbd5e1; background:#f8fafc; padding:8px;">Quarterfinals</th>'
            '<th colspan="2" style="border: 1px solid #cbd5e1; background:#f8fafc; padding:8px;">Semifinals</th>'
            '<th colspan="2" style="border: 1px solid #cbd5e1; background:#f8fafc; padding:8px;">Finals</th></tr>'
            '<tr><th style="border: 1px solid #cbd5e1; background:#f8fafc; padding:6px;">W</th><th style="border: 1px solid #cbd5e1; background:#f8fafc; padding:6px;">L</th>'
            '<th style="border: 1px solid #cbd5e1; background:#f8fafc; padding:6px;">W</th><th style="border: 1px solid #cbd5e1; background:#f8fafc; padding:6px;">L</th>'
            '<th style="border: 1px solid #cbd5e1; background:#f8fafc; padding:6px;">W</th><th style="border: 1px solid #cbd5e1; background:#f8fafc; padding:6px;">L</th>'
            '<th style="border: 1px solid #cbd5e1; background:#f8fafc; padding:6px;">W</th><th style="border: 1px solid #cbd5e1; background:#f8fafc; padding:6px;">L</th></tr></thead><tbody>'
            + "".join([
                f'<tr><td style="border: 1px solid #e2e8f0; padding:7px; font-weight:600;">{r["Team"]}</td>'
                f'<td style="border: 1px solid #e2e8f0; padding:7px;">{r["Appearances"]}</td>'
                f'<td style="border: 1px solid #e2e8f0; padding:7px;">{r["Byes"]}</td>'
                f'<td style="border: 1px solid #e2e8f0; padding:7px;">{r["Total_W"]}</td><td style="border: 1px solid #e2e8f0; padding:7px;">{r["Total_L"]}</td>'
                f'<td style="border: 1px solid #e2e8f0; padding:7px;">{r["QF_W"]}</td><td style="border: 1px solid #e2e8f0; padding:7px;">{r["QF_L"]}</td>'
                f'<td style="border: 1px solid #e2e8f0; padding:7px;">{r["SF_W"]}</td><td style="border: 1px solid #e2e8f0; padding:7px;">{r["SF_L"]}</td>'
                f'<td style="border: 1px solid #e2e8f0; padding:7px; font-weight:700;">{r["F_W"]}</td><td style="border: 1px solid #e2e8f0; padding:7px;">{r["F_L"]}</td></tr>'
                for _, r in df_po.iterrows()
            ])
            + "</tbody></table>"
        )
        st.markdown(po_html, unsafe_allow_html=True)

# ================= TAB 8: DRAFT =================
elif active_tab == "Draft":
    draft_tab.render(box_df)

# ================= TAB 9: TRANSACTIONS =================
elif active_tab == "Transactions":
    # Cached modules loaded cleanly without importlib.reload memory churn
    transactions_tab.render(box_df)

# ================= TAB 10: PLAYERS =================
elif active_tab == "Players":
    players_tab.render(box_df, render_player_records_fn=render_player_records_section)

# ================= TAB 11: DEADBALL ERA =================
elif active_tab == "Deadball Era":
    deadball_tab.render()
    
