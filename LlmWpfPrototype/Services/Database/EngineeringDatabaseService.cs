using System.Globalization;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Simulation;
using Microsoft.Data.Sqlite;

namespace LlmWpfPrototype.Services.Database;

/// <summary>
/// Zero-deployment embedded SQLite engineering knowledge, FEA experience sample bank,
/// CBR case library, ReAct cross-project memory, and surrogate calibration audit store.
/// Single local file (engineering_experience.db) in WAL mode — coexists 100% compatibly with JSON project storage.
/// </summary>
[LlmWpfPrototype.Services.Chat.SystemCapability(
    "工程经验数据库与指纹缓存",
    "数据沉淀与检索",
    "本地 SQLite 工程经验库自动沉淀历史四维实算样本、疲劳热点与优化轨迹，支持同参数 0 秒指纹缓存复用、相似/反事实案例检索与代理模型库外误差持续审计。",
    Order = 60)]
public sealed class EngineeringDatabaseService
{
    public const string DefaultFileName = "engineering_experience.db";
    public const string SchemaVersion = "1.0.0";
    /// <summary>
    /// Strict Pure-4D single-template predicate (Beam + 29 SHELL181 plates + prestressed modal f1)
    /// used to isolate legacy beam-only calibration/backfill rows from PI-GP, CBR, ReAct memory, and default UI.
    /// </summary>
    public const string Pure4DSqlPredicate = "(shell_elems >= 7000 AND modal_f1_hz > 0.1)";

    private static readonly Lazy<EngineeringDatabaseService> DefaultInstance =
        new(() => new EngineeringDatabaseService(ResolveDefaultDatabasePath(), autoSeedOnInit: true));

    /// <summary>
    /// Optional test seam so isolated tests can redirect ambient DB lookups to a temp SQLite file
    /// without touching the user's real database.
    /// </summary>
    public static EngineeringDatabaseService? AmbientOverrideForTests { get; set; }

    public static EngineeringDatabaseService Default => AmbientOverrideForTests ?? DefaultInstance.Value;

    private readonly object _sync = new();
    private readonly string _dbPath;
    private readonly string _connectionString;
    private int _cacheHitCount;
    private long _feaSamplesRevision;
    private long _lastDbStampTicks;
    private long _lastDbStampCheckTickMs;

    public string DatabasePath => _dbPath;

    /// <summary>
    /// Raised outside the internal lock whenever FEA samples, cache hits, calibration logs, or trajectories change.
    /// </summary>
    public event Action? DataChanged;

    private void NotifyDataChanged()
    {
        try
        {
            DataChanged?.Invoke();
        }
        catch
        {
            // Never allow UI listeners to break database persistence.
        }
    }

    public EngineeringDatabaseService(string dbFilePath, bool autoSeedOnInit = true)
    {
        if (string.IsNullOrWhiteSpace(dbFilePath))
        {
            throw new ArgumentException("Database file path cannot be empty.", nameof(dbFilePath));
        }

        _dbPath = Path.GetFullPath(dbFilePath);
        var dir = Path.GetDirectoryName(_dbPath);
        if (!string.IsNullOrWhiteSpace(dir))
        {
            Directory.CreateDirectory(dir);
        }

        _connectionString = new SqliteConnectionStringBuilder
        {
            DataSource = _dbPath,
            Mode = SqliteOpenMode.ReadWriteCreate,
            Cache = SqliteCacheMode.Shared,
            Pooling = false
        }.ToString();

        EnsureSchema();
        if (autoSeedOnInit)
        {
            SeedFoundationalEngineeringTables();
            ApplyPersistedMaterialPricesToCatalog();
        }
    }

    public static string ResolveDefaultDatabasePath() =>
        Path.Combine(AppPaths.DataDirectory, DefaultFileName);

    private SqliteConnection OpenConnection()
    {
        var conn = new SqliteConnection(_connectionString);
        conn.Open();
        using var pragma = conn.CreateCommand();
        pragma.CommandText = "PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON; PRAGMA synchronous=NORMAL; PRAGMA busy_timeout=5000;";
        pragma.ExecuteNonQuery();
        return conn;
    }

    private void EnsureSchema()
    {
        lock (_sync)
        {
            using var conn = OpenConnection();
            using var cmd = conn.CreateCommand();
            cmd.CommandText = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS materials (
    code TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    family TEXT NOT NULL,
    standard_ref TEXT NOT NULL,
    elastic_modulus_mpa REAL NOT NULL,
    poisson_ratio REAL NOT NULL,
    density_kg_m3 REAL NOT NULL,
    yield_strength_mpa REAL NOT NULL,
    tensile_strength_mpa REAL NOT NULL,
    welded_haz_strength_mpa REAL NOT NULL,
    allowable_a_mpa REAL NOT NULL,
    allowable_b_mpa REAL NOT NULL,
    allowable_c_mpa REAL NOT NULL,
    min_wall_mild_mm REAL NOT NULL,
    min_wall_moderate_mm REAL NOT NULL,
    min_wall_severe_mm REAL NOT NULL,
    min_walkway_plate_mm REAL NOT NULL,
    unit_price_rmb_t REAL NOT NULL,
    fabrication_multiplier REAL NOT NULL,
    is_weldable INTEGER NOT NULL,
    source_kind TEXT NOT NULL,
    updated_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS standard_sections (
    spec_key TEXT PRIMARY KEY,
    side_a_mm REAL NOT NULL,
    side_b_mm REAL NOT NULL,
    wall_t_mm REAL NOT NULL,
    is_square INTEGER NOT NULL,
    area_cm2 REAL NOT NULL,
    mass_kg_m REAL NOT NULL,
    ix_cm4 REAL NOT NULL,
    iy_cm4 REAL NOT NULL,
    rx_cm REAL NOT NULL,
    ry_cm REAL NOT NULL,
    is_gbt6728_standard INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS cad_domain_parts (
    rel_path TEXT PRIMARY KEY,
    domain_id TEXT NOT NULL,
    domain_name TEXT NOT NULL,
    qty INTEGER NOT NULL,
    baseline_mass_kg REAL NOT NULL,
    modeling_mode TEXT NOT NULL,
    cad_policy TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fea_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    param_fingerprint TEXT NOT NULL UNIQUE,
    source_kind TEXT NOT NULL,
    project_id TEXT NOT NULL DEFAULT '',
    case_label TEXT NOT NULL DEFAULT '',
    scheme_label TEXT NOT NULL DEFAULT '',
    scenario_tag TEXT NOT NULL DEFAULT '',
    template_sha256 TEXT NOT NULL DEFAULT '',
    upper_b REAL NOT NULL,
    upper_h REAL NOT NULL,
    upper_t REAL NOT NULL,
    lower_b REAL NOT NULL,
    lower_h REAL NOT NULL,
    lower_t REAL NOT NULL,
    col70_t REAL NOT NULL,
    web_t REAL NOT NULL,
    tower_t REAL NOT NULL,
    plate_mid_t REAL NOT NULL,
    plate_inc_t REAL NOT NULL,
    plate_kick_t REAL NOT NULL,
    portal_tf REAL NOT NULL,
    portal_tw REAL NOT NULL,
    guardrail_b REAL NOT NULL,
    guardrail_t REAL NOT NULL,
    flange_t REAL NOT NULL,
    truss_mat TEXT NOT NULL,
    portal_mat TEXT NOT NULL,
    guardrail_mat TEXT NOT NULL,
    plate_mat TEXT NOT NULL,
    plate_mat_ratio REAL NOT NULL,
    live_load_kg REAL NOT NULL,
    wind_pa REAL NOT NULL,
    standing_n REAL NOT NULL,
    corrosion_level INTEGER NOT NULL,
    fatigue_class TEXT NOT NULL DEFAULT 'E4',
    mass_total_kg REAL NOT NULL,
    delta_mass_kg REAL NOT NULL,
    delta_mass_pct REAL NOT NULL,
    mass_steel_kg REAL NOT NULL,
    mass_plate_kg REAL NOT NULL,
    mass_portal_kg REAL NOT NULL,
    mass_guard_kg REAL NOT NULL,
    mass_vehicle_kg REAL NOT NULL,
    lc1_stress_mpa REAL NOT NULL,
    lc1_eta_pct REAL NOT NULL,
    lc1_defl_mm REAL NOT NULL,
    lc2_stress_mpa REAL NOT NULL,
    lc2_eta_pct REAL NOT NULL,
    lc2_defl_mm REAL NOT NULL,
    lc2_wind_sway_mm REAL NOT NULL,
    lc3_stress_mpa REAL NOT NULL,
    lc3_defl_mm REAL NOT NULL,
    lc4_stress_mpa REAL NOT NULL,
    lc4_eta_pct REAL NOT NULL,
    lc4_defl_mm REAL NOT NULL,
    lc5_live_defl_mm REAL NOT NULL,
    lc1_g1_mpa REAL NOT NULL,
    lc1_g2_mpa REAL NOT NULL,
    lc1_g2c_mpa REAL NOT NULL,
    lc1_g3_mpa REAL NOT NULL,
    lc1_g4_mpa REAL NOT NULL,
    lc2_g1_mpa REAL NOT NULL,
    lc2_g2_mpa REAL NOT NULL,
    lc2_g2c_mpa REAL NOT NULL,
    lc2_g3_mpa REAL NOT NULL,
    lc2_g4_mpa REAL NOT NULL,
    portal_lc1_mpa REAL NOT NULL,
    portal_lc2_mpa REAL NOT NULL,
    portal_lc4_mpa REAL NOT NULL,
    shell_elems INTEGER NOT NULL,
    shell_mass_kg REAL NOT NULL,
    shell_allow_mpa REAL NOT NULL,
    shell_lc1_p35_mpa REAL NOT NULL,
    shell_lc7_p35_mpa REAL NOT NULL,
    shell_lc7_p35_wrel_mm REAL NOT NULL,
    shell_lc7_p17_mpa REAL NOT NULL,
    shell_lc7_p17_wrel_mm REAL NOT NULL,
    shell_lc7_p11_mpa REAL NOT NULL,
    shell_lc7_p18_mpa REAL NOT NULL,
    shell_lc7_p16_mpa REAL NOT NULL,
    shell_lc7_passed INTEGER NOT NULL,
    modal_f1_hz REAL NOT NULL,
    modal_f2_hz REAL NOT NULL,
    modal_f3_hz REAL NOT NULL,
    fatigue_k3 REAL NOT NULL,
    fatigue_k4 REAL NOT NULL,
    fatigue_delta_s_mpa REAL NOT NULL,
    fatigue_domain TEXT NOT NULL DEFAULT '',
    overturning_k1 REAL NOT NULL,
    overturning_k2 REAL NOT NULL,
    light_rail_kn REAL NOT NULL,
    buck_g2_eta_pct REAL NOT NULL,
    buck_g3_eta_pct REAL NOT NULL,
    safety_passed INTEGER NOT NULL,
    cost_rmb REAL NOT NULL,
    compliance_passed INTEGER NOT NULL,
    compliance_verdict TEXT NOT NULL DEFAULT '',
    elapsed_ms INTEGER NOT NULL,
    case_dir TEXT NOT NULL DEFAULT '',
    contour_disp_path TEXT NOT NULL DEFAULT '',
    contour_stress_path TEXT NOT NULL DEFAULT '',
    contour_lc7_path TEXT NOT NULL DEFAULT '',
    created_at_utc TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_fea_samples_query
    ON fea_samples(truss_mat, compliance_passed, live_load_kg, wind_pa);

CREATE INDEX IF NOT EXISTS idx_fea_samples_source
    ON fea_samples(source_kind, created_at_utc DESC);

CREATE TABLE IF NOT EXISTS fea_fatigue_hotspots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sample_id INTEGER NOT NULL REFERENCES fea_samples(id) ON DELETE CASCADE,
    domain_id TEXT NOT NULL,
    domain_name TEXT NOT NULL,
    elem_id INTEGER NOT NULL,
    location_mm TEXT NOT NULL DEFAULT '',
    sigma_min_mpa REAL NOT NULL,
    sigma_max_mpa REAL NOT NULL,
    delta_sigma_mpa REAL NOT NULL,
    stress_ratio_r REAL NOT NULL,
    nf_k3 REAL NOT NULL,
    nf_k4 REAL NOT NULL,
    life_text_k4 TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_fatigue_hotspots_sample ON fea_fatigue_hotspots(sample_id);

CREATE TABLE IF NOT EXISTS design_cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_code TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    scene_tags TEXT NOT NULL DEFAULT '',
    project_id TEXT NOT NULL DEFAULT '',
    release_tag TEXT NOT NULL DEFAULT '',
    fea_sample_id INTEGER REFERENCES fea_samples(id) ON DELETE SET NULL,
    is_official_release INTEGER NOT NULL DEFAULT 0,
    gates_passed_count INTEGER NOT NULL DEFAULT 0,
    sw_mass_delta_pct REAL NOT NULL DEFAULT 0,
    word_report_path TEXT NOT NULL DEFAULT '',
    dwg_binder_path TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS optimization_trajectories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL DEFAULT '',
    user_goal TEXT NOT NULL,
    corrosion_level INTEGER NOT NULL,
    max_rounds INTEGER NOT NULL,
    actual_rounds INTEGER NOT NULL,
    converged INTEGER NOT NULL,
    used_experience_memory INTEGER NOT NULL DEFAULT 0,
    final_sample_id INTEGER REFERENCES fea_samples(id) ON DELETE SET NULL,
    final_verdict TEXT NOT NULL DEFAULT '',
    total_elapsed_ms INTEGER NOT NULL DEFAULT 0,
    created_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS optimization_rounds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trajectory_id INTEGER NOT NULL REFERENCES optimization_trajectories(id) ON DELETE CASCADE,
    round_number INTEGER NOT NULL,
    params_json TEXT NOT NULL DEFAULT '',
    thought TEXT NOT NULL DEFAULT '',
    guardrail_passed_initially INTEGER NOT NULL,
    self_corrected INTEGER NOT NULL,
    guardrail_violations TEXT NOT NULL DEFAULT '',
    fea_sample_id INTEGER REFERENCES fea_samples(id) ON DELETE SET NULL,
    contour_observation TEXT NOT NULL DEFAULT '',
    llm_reflection TEXT NOT NULL DEFAULT '',
    llm_converged INTEGER NOT NULL,
    ansys_elapsed_ms INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_opt_rounds_traj ON optimization_rounds(trajectory_id, round_number);

CREATE TABLE IF NOT EXISTS surrogate_calibration_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sample_id INTEGER NOT NULL REFERENCES fea_samples(id) ON DELETE CASCADE,
    training_sample_count INTEGER NOT NULL,
    truss_mat TEXT NOT NULL,
    pred_mass_kg REAL NOT NULL,
    actual_mass_kg REAL NOT NULL,
    pred_lc2_stress REAL NOT NULL,
    actual_lc2_stress REAL NOT NULL,
    pred_lc2_defl REAL NOT NULL,
    actual_lc2_defl REAL NOT NULL,
    pred_lc7_stress REAL NOT NULL,
    actual_lc7_stress REAL NOT NULL,
    err_mass_pct REAL NOT NULL,
    err_lc2_stress_pct REAL NOT NULL,
    err_lc2_defl_pct REAL NOT NULL,
    err_lc7_pct REAL NOT NULL,
    created_at_utc TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_surrogate_logs_sample ON surrogate_calibration_logs(sample_id);

CREATE TABLE IF NOT EXISTS cad_sync_audits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL DEFAULT '',
    scheme_label TEXT NOT NULL DEFAULT '',
    affected_parts INTEGER NOT NULL,
    affected_dims INTEGER NOT NULL,
    succeeded INTEGER NOT NULL,
    rolled_back INTEGER NOT NULL,
    sw_mass_kg REAL NOT NULL,
    apdl_mass_kg REAL NOT NULL,
    mass_delta_pct REAL NOT NULL,
    rebuild_errors INTEGER NOT NULL,
    rebuild_warnings INTEGER NOT NULL,
    elapsed_ms INTEGER NOT NULL,
    created_at_utc TEXT NOT NULL
);
""";
            cmd.ExecuteNonQuery();

            using var meta = conn.CreateCommand();
            meta.CommandText = """
INSERT INTO schema_meta(key, value) VALUES ('schema_version', $ver)
ON CONFLICT(key) DO UPDATE SET value = excluded.value;
INSERT OR IGNORE INTO schema_meta(key, value) VALUES ('cache_hit_count', '0');
""";
            meta.Parameters.AddWithValue("$ver", SchemaVersion);
            meta.ExecuteNonQuery();

            using var readHits = conn.CreateCommand();
            readHits.CommandText = "SELECT value FROM schema_meta WHERE key = 'cache_hit_count';";
            if (int.TryParse(readHits.ExecuteScalar()?.ToString(), out var hits))
            {
                _cacheHitCount = hits;
            }
        }
    }

    /// <summary>
    /// Computes deterministic SHA-256 parameter fingerprint across all 17 geometric dimensions,
    /// 4 zone materials, live/wind/standing loads, corrosion level, and APDL template SHA-256.
    /// </summary>
    public static string ComputeParameterFingerprint(
        FiveDomainParameterTarget target,
        CorrosionEnvironmentLevel corrosion = CorrosionEnvironmentLevel.Moderate,
        string? templateSha256 = null)
    {
        var trussCode = VehicleMaterialCatalogService.NormalizeMaterialCodeAlias(
            string.IsNullOrWhiteSpace(target.TrussMaterialCode) ? "Q355B" : target.TrussMaterialCode).ToUpperInvariant();
        var portalCode = VehicleMaterialCatalogService.NormalizeMaterialCodeAlias(
            string.IsNullOrWhiteSpace(target.PortalMaterialCode) ? "Q355B" : target.PortalMaterialCode).ToUpperInvariant();
        var guardCode = VehicleMaterialCatalogService.NormalizeMaterialCodeAlias(
            string.IsNullOrWhiteSpace(target.GuardrailMaterialCode) ? trussCode : target.GuardrailMaterialCode).ToUpperInvariant();
        var plateCode = VehicleMaterialCatalogService.NormalizeMaterialCodeAlias(
            target.EffectivePlateMaterialCode).ToUpperInvariant();
        var tpl = (string.IsNullOrWhiteSpace(templateSha256) ? FiveDomainApdlVerificationService.ReviewedTemplateSha256 : templateSha256).Trim().ToUpperInvariant();
        var windPa = target.WindPressurePa <= 0 ? 125.0 : target.WindPressurePa;
        var standN = target.StandingLoadN <= 100.0 ? 3500.0 : target.StandingLoadN;
        var canonical = string.Format(
            CultureInfo.InvariantCulture,
            "V1|G1={0:0.00}x{1:0.00}x{2:0.00}|G2={3:0.00}x{4:0.00}x{5:0.00}|G2C={6:0.00}|G3={7:0.00}|G4={8:0.00}|G6={9:0.00}/{10:0.00}/{11:0.00}|G5={12:0.00}/{13:0.00}|G7={14:0.00}x{15:0.00}|G8={16:0.00}|M={17}/{18}/{19}/{20}|L={21:0.0}|W={22:0.0}|S={23:0}|C={24}|T={25}",
            target.UpperB, target.UpperH, target.UpperT,
            target.LowerB, target.LowerH, target.LowerT,
            target.Col70T, target.WebT, target.TowerT,
            target.PlateMidT, target.PlateIncT, target.EffectivePlateKickT,
            target.PortalTf, target.PortalTw,
            target.GuardrailB, target.GuardrailT, target.FlangeT,
            trussCode, portalCode, guardCode, plateCode,
            target.RatedLiveLoadKg, windPa, standN, (int)corrosion, tpl);
        var hash = SHA256.HashData(Encoding.UTF8.GetBytes(canonical));
        return Convert.ToHexString(hash);
    }

    /// <summary>
    /// Strict 0A-3A fingerprint entry point. The template identity is mandatory
    /// and the historical Ch3 template is rejected before any database access.
    /// </summary>
    public static string ComputeCleanPiGpParameterFingerprint(
        FiveDomainParameterTarget target,
        CorrosionEnvironmentLevel corrosion,
        string conventionVersion,
        string templateSha256)
    {
        if (!string.Equals(conventionVersion, "0A-3A", StringComparison.OrdinalIgnoreCase))
        {
            throw new ArgumentException("Clean PI-GP requires convention 0A-3A", nameof(conventionVersion));
        }
        if (string.IsNullOrWhiteSpace(templateSha256))
        {
            throw new ArgumentException("Clean PI-GP requires an explicit template identity", nameof(templateSha256));
        }
        if (string.Equals(templateSha256.Trim(), FiveDomainApdlVerificationService.ReviewedTemplateSha256,
                          StringComparison.OrdinalIgnoreCase))
        {
            throw new ArgumentException("The legacy Ch3 template cannot enter clean PI-GP", nameof(templateSha256));
        }
        return ComputeParameterFingerprint(target, corrosion, templateSha256.Trim());
    }

    public IReadOnlyList<FeaSampleRecord> QueryStrictCleanPiGpSamples(int maxSamples = 400)
    {
        var candidates = QuerySamplesForGpTraining(Math.Max(maxSamples * 4, 400));
        return PhysicsInformedGaussianProcessService.SelectStrictCleanTrainingPool(candidates, maxSamples);
    }

    public void SeedFoundationalEngineeringTables()
    {
        lock (_sync)
        {
            using var conn = OpenConnection();
            using var tx = conn.BeginTransaction();

            // 1. Seed materials from VehicleMaterialCatalogService (INSERT OR IGNORE to preserve user price edits!)
            var materials = VehicleMaterialCatalogService.Load().Materials;
            foreach (var m in materials)
            {
                using var cmd = conn.CreateCommand();
                cmd.Transaction = tx;
                cmd.CommandText = """
INSERT OR IGNORE INTO materials (
    code, display_name, family, standard_ref, elastic_modulus_mpa, poisson_ratio, density_kg_m3,
    yield_strength_mpa, tensile_strength_mpa, welded_haz_strength_mpa,
    allowable_a_mpa, allowable_b_mpa, allowable_c_mpa,
    min_wall_mild_mm, min_wall_moderate_mm, min_wall_severe_mm, min_walkway_plate_mm,
    unit_price_rmb_t, fabrication_multiplier, is_weldable, source_kind, updated_at_utc
) VALUES (
    $code, $name, $fam, $std, $e, $nu, $rho,
    $fy, $fu, $haz, $aa, $ab, $ac,
    $wm, $wmod, $ws, $wp, $price, $fab, $weld, $src, $ts
);
""";
                BindMaterialParams(cmd, m, m.IsCustomAiRetrieved ? "ai_lookup" : "catalog_seed");
                cmd.ExecuteNonQuery();
            }

            // 2. Seed GB/T 6728-2025 standard hollow sections
            var specs = GbT6728SectionCatalogService.GetAllStandardSpecs();
            foreach (var s in specs)
            {
                var sideA = Math.Max(s.WidthMm, s.HeightMm);
                var sideB = Math.Min(s.WidthMm, s.HeightMm);
                var key = string.Format(CultureInfo.InvariantCulture, "{0:0.#}x{1:0.#}x{2:0.#}", sideA, sideB, s.ThicknessMm);
                using var cmd = conn.CreateCommand();
                cmd.Transaction = tx;
                cmd.CommandText = """
INSERT OR REPLACE INTO standard_sections (
    spec_key, side_a_mm, side_b_mm, wall_t_mm, is_square, area_cm2, mass_kg_m, ix_cm4, iy_cm4, rx_cm, ry_cm, is_gbt6728_standard
) VALUES (
    $key, $a, $b, $t, $sq, $area, $mass, $ix, $iy, $rx, $ry, 1
);
""";
                cmd.Parameters.AddWithValue("$key", key);
                cmd.Parameters.AddWithValue("$a", (double)sideA);
                cmd.Parameters.AddWithValue("$b", (double)sideB);
                cmd.Parameters.AddWithValue("$t", (double)s.ThicknessMm);
                cmd.Parameters.AddWithValue("$sq", sideA == sideB ? 1 : 0);
                cmd.Parameters.AddWithValue("$area", (double)s.RoundedAreaCm2);
                cmd.Parameters.AddWithValue("$mass", (double)s.RoundedLineMassKgPerM);
                cmd.Parameters.AddWithValue("$ix", (double)s.RoundedIxCm4);
                cmd.Parameters.AddWithValue("$iy", (double)s.RoundedIyCm4);
                cmd.Parameters.AddWithValue("$rx", (double)s.RoundedRxCm);
                cmd.Parameters.AddWithValue("$ry", (double)s.RoundedRyCm);
                cmd.ExecuteNonQuery();
            }

            // 3. Seed CAD 8-domain whitelist parts from Config/cad-tier1-five-domain-whitelist.json
            SeedCadWhitelistParts(conn, tx);

            tx.Commit();
        }
    }

    private static void SeedCadWhitelistParts(SqliteConnection conn, SqliteTransaction tx)
    {
        var path = ResolveConfigPath("cad-tier1-five-domain-whitelist.json");
        if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
        {
            return;
        }

        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(path, Encoding.UTF8));
            if (doc.RootElement.TryGetProperty("domains", out var domains) && domains.ValueKind == JsonValueKind.Array)
            {
                foreach (var dom in domains.EnumerateArray())
                {
                    var domId = dom.TryGetProperty("domain_id", out var dId) ? dId.GetString() ?? string.Empty : string.Empty;
                    var domName = dom.TryGetProperty("name", out var dNm) ? dNm.GetString() ?? string.Empty : string.Empty;
                    var policy = dom.TryGetProperty("recommended_cad_mode", out var dPol) ? dPol.GetString() ?? "Tier1" : "Tier1";
                    if (!dom.TryGetProperty("parts", out var parts) || parts.ValueKind != JsonValueKind.Array)
                    {
                        continue;
                    }

                    foreach (var p in parts.EnumerateArray())
                    {
                        var rel = p.TryGetProperty("rel_path", out var rp) ? rp.GetString() ?? string.Empty : string.Empty;
                        if (string.IsNullOrWhiteSpace(rel)) continue;
                        var qty = p.TryGetProperty("qty", out var q) && q.TryGetInt32(out var qv) ? qv : 1;
                        var mass = p.TryGetProperty("mass_kg", out var m) && m.TryGetDouble(out var mv) ? mv : 0.0;
                        var mode = p.TryGetProperty("modeling", out var md) ? md.GetString() ?? "ThinWallTube" : "ThinWallTube";

                        using var cmd = conn.CreateCommand();
                        cmd.Transaction = tx;
                        cmd.CommandText = """
INSERT OR REPLACE INTO cad_domain_parts(rel_path, domain_id, domain_name, qty, baseline_mass_kg, modeling_mode, cad_policy)
VALUES ($rel, $did, $dnm, $qty, $mass, $mode, $pol);
""";
                        cmd.Parameters.AddWithValue("$rel", rel);
                        cmd.Parameters.AddWithValue("$did", domId);
                        cmd.Parameters.AddWithValue("$dnm", domName);
                        cmd.Parameters.AddWithValue("$qty", qty);
                        cmd.Parameters.AddWithValue("$mass", mass);
                        cmd.Parameters.AddWithValue("$mode", mode);
                        cmd.Parameters.AddWithValue("$pol", policy);
                        cmd.ExecuteNonQuery();
                    }
                }
            }

            if (doc.RootElement.TryGetProperty("coverage_summary", out var cov) &&
                cov.TryGetProperty("excluded_nonstandard_parts", out var excl) &&
                excl.ValueKind == JsonValueKind.Array)
            {
                foreach (var p in excl.EnumerateArray())
                {
                    var rel = p.TryGetProperty("rel_path", out var rp) ? rp.GetString() ?? string.Empty : string.Empty;
                    if (string.IsNullOrWhiteSpace(rel)) continue;
                    var mass = p.TryGetProperty("mass_kg", out var m) && m.TryGetDouble(out var mv) ? mv : 0.0;
                    var reason = p.TryGetProperty("reason", out var rs) ? rs.GetString() ?? "Excluded" : "Excluded";
                    using var cmd = conn.CreateCommand();
                    cmd.Transaction = tx;
                    cmd.CommandText = """
INSERT OR REPLACE INTO cad_domain_parts(rel_path, domain_id, domain_name, qty, baseline_mass_kg, modeling_mode, cad_policy)
VALUES ($rel, 'EXCLUDED_GUARD', '安全排除防干涉件', 1, $mass, 'Locked', $pol);
""";
                    cmd.Parameters.AddWithValue("$rel", rel);
                    cmd.Parameters.AddWithValue("$mass", mass);
                    cmd.Parameters.AddWithValue("$pol", reason);
                    cmd.ExecuteNonQuery();
                }
            }
        }
        catch
        {
            // Non-fatal if whitelist file is unavailable in stripped test run
        }
    }

    public static string? ResolveConfigPath(string fileName)
    {
        var candidates = new[]
        {
            Path.Combine(AppPaths.BundledConfigDirectory, fileName),
            Path.Combine(AppPaths.BaseDirectory, "Config", fileName),
            Path.Combine(Path.GetDirectoryName(typeof(EngineeringDatabaseService).Assembly.Location) ?? string.Empty, "Config", fileName),
            Path.Combine(AppPaths.ProjectRoot, "Config", fileName)
        };
        return candidates.FirstOrDefault(p => !string.IsNullOrWhiteSpace(p) && File.Exists(p));
    }

    public void UpsertMaterial(EngineeringMaterialSpec spec, string sourceKind = "user_edit")
    {
        ArgumentNullException.ThrowIfNull(spec);
        lock (_sync)
        {
            using var conn = OpenConnection();
            using var cmd = conn.CreateCommand();
            cmd.CommandText = """
INSERT INTO materials (
    code, display_name, family, standard_ref, elastic_modulus_mpa, poisson_ratio, density_kg_m3,
    yield_strength_mpa, tensile_strength_mpa, welded_haz_strength_mpa,
    allowable_a_mpa, allowable_b_mpa, allowable_c_mpa,
    min_wall_mild_mm, min_wall_moderate_mm, min_wall_severe_mm, min_walkway_plate_mm,
    unit_price_rmb_t, fabrication_multiplier, is_weldable, source_kind, updated_at_utc
) VALUES (
    $code, $name, $fam, $std, $e, $nu, $rho,
    $fy, $fu, $haz, $aa, $ab, $ac,
    $wm, $wmod, $ws, $wp, $price, $fab, $weld, $src, $ts
)
ON CONFLICT(code) DO UPDATE SET
    display_name = excluded.display_name,
    family = excluded.family,
    standard_ref = excluded.standard_ref,
    elastic_modulus_mpa = excluded.elastic_modulus_mpa,
    poisson_ratio = excluded.poisson_ratio,
    density_kg_m3 = excluded.density_kg_m3,
    yield_strength_mpa = excluded.yield_strength_mpa,
    tensile_strength_mpa = excluded.tensile_strength_mpa,
    welded_haz_strength_mpa = excluded.welded_haz_strength_mpa,
    allowable_a_mpa = excluded.allowable_a_mpa,
    allowable_b_mpa = excluded.allowable_b_mpa,
    allowable_c_mpa = excluded.allowable_c_mpa,
    min_wall_mild_mm = excluded.min_wall_mild_mm,
    min_wall_moderate_mm = excluded.min_wall_moderate_mm,
    min_wall_severe_mm = excluded.min_wall_severe_mm,
    min_walkway_plate_mm = excluded.min_walkway_plate_mm,
    unit_price_rmb_t = excluded.unit_price_rmb_t,
    fabrication_multiplier = excluded.fabrication_multiplier,
    is_weldable = excluded.is_weldable,
    source_kind = excluded.source_kind,
    updated_at_utc = excluded.updated_at_utc;
""";
            BindMaterialParams(cmd, spec, sourceKind);
            cmd.ExecuteNonQuery();
        }
    }

    public bool UpdateMaterialUnitPrice(string materialCode, double unitPriceRmbPerTonne, double? fabricationMultiplier = null)
    {
        if (string.IsNullOrWhiteSpace(materialCode) || unitPriceRmbPerTonne <= 0)
        {
            return false;
        }

        var code = materialCode.Trim();
        lock (_sync)
        {
            using var conn = OpenConnection();
            using var cmd = conn.CreateCommand();
            cmd.CommandText = fabricationMultiplier.HasValue && fabricationMultiplier.Value > 0.5
                ? "UPDATE materials SET unit_price_rmb_t = $p, fabrication_multiplier = $f, source_kind = 'user_price_edit', updated_at_utc = $ts WHERE UPPER(code) = UPPER($c);"
                : "UPDATE materials SET unit_price_rmb_t = $p, source_kind = 'user_price_edit', updated_at_utc = $ts WHERE UPPER(code) = UPPER($c);";
            cmd.Parameters.AddWithValue("$p", Math.Round(unitPriceRmbPerTonne, 2));
            if (fabricationMultiplier.HasValue && fabricationMultiplier.Value > 0.5)
            {
                cmd.Parameters.AddWithValue("$f", Math.Round(fabricationMultiplier.Value, 3));
            }
            cmd.Parameters.AddWithValue("$ts", DateTime.UtcNow.ToString("O"));
            cmd.Parameters.AddWithValue("$c", code);
            var rows = cmd.ExecuteNonQuery();
            if (rows > 0)
            {
                VehicleMaterialCatalogService.ApplyPriceOverrideInMemory(code, unitPriceRmbPerTonne, fabricationMultiplier);
                return true;
            }
            return false;
        }
    }

    public void ApplyPersistedMaterialPricesToCatalog()
    {
        lock (_sync)
        {
            using var conn = OpenConnection();
            using var cmd = conn.CreateCommand();
            cmd.CommandText = "SELECT code, unit_price_rmb_t, fabrication_multiplier FROM materials WHERE source_kind IN ('user_price_edit', 'quote_csv_import');";
            using var r = cmd.ExecuteReader();
            while (r.Read())
            {
                var code = r.GetString(0);
                var price = r.GetDouble(1);
                var fab = r.GetDouble(2);
                VehicleMaterialCatalogService.ApplyPriceOverrideInMemory(code, price, fab);
            }
        }
    }

    public IReadOnlyList<EngineeringMaterialSpec> QueryMaterials()
    {
        return QueryMaterialRowsWithMeta().Select(x => x.Spec).ToList();
    }

    public IReadOnlyList<(EngineeringMaterialSpec Spec, string SourceKind, string UpdatedDateText)> QueryMaterialRowsWithMeta()
    {
        lock (_sync)
        {
            var list = new List<(EngineeringMaterialSpec, string, string)>();
            using var conn = OpenConnection();
            using var cmd = conn.CreateCommand();
            cmd.CommandText = """
SELECT code, display_name, family, standard_ref, elastic_modulus_mpa, poisson_ratio, density_kg_m3,
       yield_strength_mpa, tensile_strength_mpa, welded_haz_strength_mpa,
       allowable_a_mpa, allowable_b_mpa, allowable_c_mpa,
       min_wall_mild_mm, min_wall_moderate_mm, min_wall_severe_mm, min_walkway_plate_mm,
       unit_price_rmb_t, fabrication_multiplier, is_weldable, source_kind, updated_at_utc
FROM materials
ORDER BY CASE family WHEN 'Steel' THEN 0 WHEN 'Aluminum' THEN 1 ELSE 2 END, code ASC;
""";
            using var r = cmd.ExecuteReader();
            while (r.Read())
            {
                var src = r.GetString(20);
                var dt = ParseUtc(r.GetString(21)).ToLocalTime();
                var spec = new EngineeringMaterialSpec
                {
                    Code = r.GetString(0),
                    DisplayName = r.GetString(1),
                    Family = r.GetString(2),
                    StandardRef = r.GetString(3),
                    ElasticModulusMpa = r.GetDouble(4),
                    PoissonRatio = r.GetDouble(5),
                    DensityKgPerM3 = r.GetDouble(6),
                    YieldStrengthMpa = r.GetDouble(7),
                    TensileStrengthMpa = r.GetDouble(8),
                    WeldedHazStrengthMpa = r.GetDouble(9),
                    AllowableComboAMpa = r.GetDouble(10),
                    AllowableComboBMpa = r.GetDouble(11),
                    AllowableComboCMpa = r.GetDouble(12),
                    MinWallMildMm = (decimal)r.GetDouble(13),
                    MinWallModerateMm = (decimal)r.GetDouble(14),
                    MinWallSevereMm = (decimal)r.GetDouble(15),
                    MinWalkwayPlateMm = (decimal)r.GetDouble(16),
                    UnitPriceRmbPerTonne = r.GetDouble(17),
                    FabricationMultiplier = r.GetDouble(18),
                    IsWeldable = r.GetInt32(19) != 0,
                    IsCustomAiRetrieved = string.Equals(src, "ai_lookup", StringComparison.OrdinalIgnoreCase)
                };
                list.Add((spec, src, dt.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture)));
            }
            return list;
        }
    }

    /// <summary>
    /// Imports enterprise procurement material prices from a CSV file (columns: code, unit_price_rmb_t [, fabrication_multiplier]).
    /// </summary>
    public (int UpdatedCount, int SkippedCount, string Summary) ImportMaterialPricesFromCsv(string csvFilePath)
    {
        if (string.IsNullOrWhiteSpace(csvFilePath) || !File.Exists(csvFilePath))
        {
            return (0, 0, "未找到指定的采购报价 CSV 文件。");
        }

        var updated = 0;
        var skipped = 0;
        var nowIso = DateTime.UtcNow.ToString("O");
        lock (_sync)
        {
            using var conn = OpenConnection();
            using var tx = conn.BeginTransaction();
            foreach (var rawLine in File.ReadLines(csvFilePath, Encoding.UTF8))
            {
                var line = rawLine.Trim().TrimStart('\uFEFF');
                if (string.IsNullOrWhiteSpace(line) || line.StartsWith('#')) continue;
                var cols = line.Split(',').Select(c => c.Trim().Trim('"')).ToArray();
                if (cols.Length < 2) { skipped++; continue; }

                var code = cols[0];
                if (!double.TryParse(cols[1], NumberStyles.Float, CultureInfo.InvariantCulture, out var price) || price < 500 || price > 500000)
                {
                    skipped++;
                    continue;
                }

                double? fab = null;
                if (cols.Length >= 3 && double.TryParse(cols[2], NumberStyles.Float, CultureInfo.InvariantCulture, out var parsedFab) && parsedFab >= 1.0 && parsedFab <= 3.5)
                {
                    fab = parsedFab;
                }

                using var cmd = conn.CreateCommand();
                cmd.Transaction = tx;
                cmd.CommandText = fab.HasValue
                    ? "UPDATE materials SET unit_price_rmb_t = $p, fabrication_multiplier = $f, source_kind = 'quote_csv_import', updated_at_utc = $ts WHERE UPPER(code) = UPPER($c);"
                    : "UPDATE materials SET unit_price_rmb_t = $p, source_kind = 'quote_csv_import', updated_at_utc = $ts WHERE UPPER(code) = UPPER($c);";
                cmd.Parameters.AddWithValue("$p", Math.Round(price, 2));
                if (fab.HasValue) cmd.Parameters.AddWithValue("$f", Math.Round(fab.Value, 3));
                cmd.Parameters.AddWithValue("$ts", nowIso);
                cmd.Parameters.AddWithValue("$c", code);
                if (cmd.ExecuteNonQuery() > 0)
                {
                    VehicleMaterialCatalogService.ApplyPriceOverrideInMemory(code, price, fab);
                    updated++;
                }
                else
                {
                    skipped++;
                }
            }

            tx.Commit();
        }

        return (updated, skipped, $"已从采购报价表刷新 {updated} 种材质参考单价（忽略 {skipped} 行表头/未匹配项）。");
    }

    public bool DeleteFeaSample(long sampleId)
    {
        if (sampleId <= 0) return false;
        bool deleted;
        lock (_sync)
        {
            using var conn = OpenConnection();
            using var cmd = conn.CreateCommand();
            cmd.CommandText = "DELETE FROM fea_samples WHERE id = $id;";
            cmd.Parameters.AddWithValue("$id", sampleId);
            deleted = cmd.ExecuteNonQuery() > 0;
            if (deleted)
            {
                Interlocked.Increment(ref _feaSamplesRevision);
            }
        }
        if (deleted)
        {
            NotifyDataChanged();
        }
        return deleted;
    }

    private static void BindMaterialParams(SqliteCommand cmd, EngineeringMaterialSpec m, string sourceKind)
    {
        cmd.Parameters.AddWithValue("$code", m.Code);
        cmd.Parameters.AddWithValue("$name", m.DisplayName);
        cmd.Parameters.AddWithValue("$fam", m.Family);
        cmd.Parameters.AddWithValue("$std", m.StandardRef);
        cmd.Parameters.AddWithValue("$e", m.ElasticModulusMpa);
        cmd.Parameters.AddWithValue("$nu", m.PoissonRatio);
        cmd.Parameters.AddWithValue("$rho", m.DensityKgPerM3);
        cmd.Parameters.AddWithValue("$fy", m.YieldStrengthMpa);
        cmd.Parameters.AddWithValue("$fu", m.TensileStrengthMpa);
        cmd.Parameters.AddWithValue("$haz", m.WeldedHazStrengthMpa);
        cmd.Parameters.AddWithValue("$aa", m.AllowableComboAMpa);
        cmd.Parameters.AddWithValue("$ab", m.AllowableComboBMpa);
        cmd.Parameters.AddWithValue("$ac", m.AllowableComboCMpa);
        cmd.Parameters.AddWithValue("$wm", (double)m.MinWallMildMm);
        cmd.Parameters.AddWithValue("$wmod", (double)m.MinWallModerateMm);
        cmd.Parameters.AddWithValue("$ws", (double)m.MinWallSevereMm);
        cmd.Parameters.AddWithValue("$wp", (double)m.MinWalkwayPlateMm);
        cmd.Parameters.AddWithValue("$price", m.EffectiveUnitPriceRmbPerTonne);
        cmd.Parameters.AddWithValue("$fab", m.EffectiveFabricationMultiplier);
        cmd.Parameters.AddWithValue("$weld", m.IsWeldable ? 1 : 0);
        cmd.Parameters.AddWithValue("$src", sourceKind);
        cmd.Parameters.AddWithValue("$ts", DateTime.UtcNow.ToString("O"));
    }

    /// <summary>
    /// Loop 1: Millisecond parameter-fingerprint cache lookup before invoking ANSYS 18.0.
    /// </summary>
    public FeaSampleRecord? TryFindCachedSample(
        FiveDomainParameterTarget target,
        CorrosionEnvironmentLevel corrosion,
        string? templateSha256 = null,
        bool requireModal = false,
        bool requireShellLc7 = false,
        bool recordHitIfFound = false)
    {
        var fp = ComputeParameterFingerprint(target, corrosion, templateSha256);
        FeaSampleRecord? foundRec = null;
        var hitRecorded = false;
        lock (_sync)
        {
            using var conn = OpenConnection();
            using var cmd = conn.CreateCommand();
            cmd.CommandText = "SELECT * FROM fea_samples WHERE param_fingerprint = $fp LIMIT 1;";
            cmd.Parameters.AddWithValue("$fp", fp);
            using var reader = cmd.ExecuteReader();
            if (!reader.Read())
            {
                return null;
            }

            var rec = ReadFeaSample(reader);
            // Isolate legacy beam-only rows from serving as cache hits for the current 4D Beam+29-Shell template when Pure-4D samples exist.
            var isCurrent4DTemplate = string.IsNullOrWhiteSpace(templateSha256) ||
                string.Equals(templateSha256, FiveDomainApdlVerificationService.ReviewedTemplateSha256, StringComparison.OrdinalIgnoreCase);
            if (isCurrent4DTemplate && (rec.ShellElementCount < 7000 || rec.ModalF1Hz <= 0.1) && HasEnoughPure4DSamples(conn, 3))
            {
                return null;
            }

            if (requireModal && rec.ModalF1Hz <= 0.01)
            {
                return null;
            }

            if (requireShellLc7 && rec.ShellElementCount <= 0)
            {
                return null;
            }

            if (recordHitIfFound)
            {
                _cacheHitCount++;
                hitRecorded = true;
                using var upd = conn.CreateCommand();
                upd.CommandText = """
INSERT INTO schema_meta(key, value) VALUES ('cache_hit_count', $cnt)
ON CONFLICT(key) DO UPDATE SET value = excluded.value;
""";
                upd.Parameters.AddWithValue("$cnt", _cacheHitCount.ToString(CultureInfo.InvariantCulture));
                upd.ExecuteNonQuery();
            }

            foundRec = rec;
        }

        if (hitRecorded)
        {
            NotifyDataChanged();
        }
        return foundRec;
    }

    public bool SampleExistsByFingerprint(string fingerprint)
    {
        lock (_sync)
        {
            using var conn = OpenConnection();
            using var cmd = conn.CreateCommand();
            cmd.CommandText = "SELECT 1 FROM fea_samples WHERE param_fingerprint = $fp LIMIT 1;";
            cmd.Parameters.AddWithValue("$fp", fingerprint);
            return cmd.ExecuteScalar() is not null;
        }
    }

    public long UpsertFeaSample(
        FeaSampleRecord sample,
        IReadOnlyList<FeaFatigueHotspotRecord>? hotspots = null)
    {
        ArgumentNullException.ThrowIfNull(sample);
        if (string.IsNullOrWhiteSpace(sample.ParamFingerprint))
        {
            sample.ParamFingerprint = ComputeParameterFingerprint(
                sample.ToParameterTarget(),
                sample.CorrosionLevel,
                sample.TemplateSha256);
        }

        lock (_sync)
        {
            using var conn = OpenConnection();
            using var tx = conn.BeginTransaction();
            using var cmd = conn.CreateCommand();
            cmd.Transaction = tx;
            cmd.CommandText = """
INSERT INTO fea_samples (
    param_fingerprint, source_kind, project_id, case_label, scheme_label, scenario_tag, template_sha256,
    upper_b, upper_h, upper_t, lower_b, lower_h, lower_t, col70_t, web_t, tower_t,
    plate_mid_t, plate_inc_t, plate_kick_t, portal_tf, portal_tw, guardrail_b, guardrail_t, flange_t,
    truss_mat, portal_mat, guardrail_mat, plate_mat, plate_mat_ratio,
    live_load_kg, wind_pa, standing_n, corrosion_level, fatigue_class,
    mass_total_kg, delta_mass_kg, delta_mass_pct, mass_steel_kg, mass_plate_kg, mass_portal_kg, mass_guard_kg, mass_vehicle_kg,
    lc1_stress_mpa, lc1_eta_pct, lc1_defl_mm, lc2_stress_mpa, lc2_eta_pct, lc2_defl_mm, lc2_wind_sway_mm,
    lc3_stress_mpa, lc3_defl_mm, lc4_stress_mpa, lc4_eta_pct, lc4_defl_mm, lc5_live_defl_mm,
    lc1_g1_mpa, lc1_g2_mpa, lc1_g2c_mpa, lc1_g3_mpa, lc1_g4_mpa,
    lc2_g1_mpa, lc2_g2_mpa, lc2_g2c_mpa, lc2_g3_mpa, lc2_g4_mpa,
    portal_lc1_mpa, portal_lc2_mpa, portal_lc4_mpa,
    shell_elems, shell_mass_kg, shell_allow_mpa, shell_lc1_p35_mpa,
    shell_lc7_p35_mpa, shell_lc7_p35_wrel_mm, shell_lc7_p17_mpa, shell_lc7_p17_wrel_mm,
    shell_lc7_p11_mpa, shell_lc7_p18_mpa, shell_lc7_p16_mpa, shell_lc7_passed,
    modal_f1_hz, modal_f2_hz, modal_f3_hz,
    fatigue_k3, fatigue_k4, fatigue_delta_s_mpa, fatigue_domain,
    overturning_k1, overturning_k2, light_rail_kn, buck_g2_eta_pct, buck_g3_eta_pct, safety_passed,
    cost_rmb, compliance_passed, compliance_verdict, elapsed_ms, case_dir,
    contour_disp_path, contour_stress_path, contour_lc7_path, created_at_utc
) VALUES (
    $fp, $src, $pid, $clbl, $slbl, $stag, $tsha,
    $ub, $uh, $ut, $lb, $lh, $lt, $c70, $wt, $tt,
    $pm, $pi, $pk, $ptf, $ptw, $gb, $gt, $ft,
    $tmat, $pmat, $gmat, $plmat, $pratio,
    $live, $wind, $stand, $corr, $fcls,
    $mtot, $dm, $dmpct, $mstl, $mplt, $mpor, $mgrd, $mveh,
    $lc1s, $lc1e, $lc1u, $lc2s, $lc2e, $lc2u, $lc2uz,
    $lc3s, $lc3u, $lc4s, $lc4e, $lc4u, $lc5u,
    $lc1g1, $lc1g2, $lc1g2c, $lc1g3, $lc1g4,
    $lc2g1, $lc2g2, $lc2g2c, $lc2g3, $lc2g4,
    $ps1, $ps2, $ps4,
    $she, $shm, $sha, $sh1,
    $shp35, $shp35w, $shp17, $shp17w,
    $shp11, $shp18, $shp16, $shpass,
    $f1, $f2, $f3,
    $fk3, $fk4, $fds, $fdom,
    $ok1, $ok2, $lrk, $bg2, $bg3, $safp,
    $cost, $cpass, $cverd, $ems, $cdir,
    $cdisp, $cstr, $clc7, $ts
)
ON CONFLICT(param_fingerprint) DO UPDATE SET
    source_kind = CASE WHEN excluded.source_kind IN ('ansys_live', 'lhs_doe') THEN excluded.source_kind ELSE fea_samples.source_kind END,
    scheme_label = CASE WHEN excluded.scheme_label <> '' THEN excluded.scheme_label ELSE fea_samples.scheme_label END,
    mass_total_kg = excluded.mass_total_kg,
    delta_mass_kg = excluded.delta_mass_kg,
    delta_mass_pct = excluded.delta_mass_pct,
    mass_steel_kg = excluded.mass_steel_kg,
    mass_plate_kg = excluded.mass_plate_kg,
    mass_portal_kg = CASE WHEN excluded.mass_portal_kg > 0 THEN excluded.mass_portal_kg ELSE fea_samples.mass_portal_kg END,
    mass_guard_kg = CASE WHEN excluded.mass_guard_kg > 0 THEN excluded.mass_guard_kg ELSE fea_samples.mass_guard_kg END,
    mass_vehicle_kg = CASE WHEN excluded.mass_vehicle_kg > 0 THEN excluded.mass_vehicle_kg ELSE fea_samples.mass_vehicle_kg END,
    lc1_stress_mpa = excluded.lc1_stress_mpa,
    lc1_eta_pct = excluded.lc1_eta_pct,
    lc1_defl_mm = excluded.lc1_defl_mm,
    lc2_stress_mpa = excluded.lc2_stress_mpa,
    lc2_eta_pct = excluded.lc2_eta_pct,
    lc2_defl_mm = excluded.lc2_defl_mm,
    lc2_wind_sway_mm = excluded.lc2_wind_sway_mm,
    lc3_stress_mpa = excluded.lc3_stress_mpa,
    lc3_defl_mm = excluded.lc3_defl_mm,
    lc4_stress_mpa = excluded.lc4_stress_mpa,
    lc4_eta_pct = excluded.lc4_eta_pct,
    lc4_defl_mm = excluded.lc4_defl_mm,
    lc5_live_defl_mm = excluded.lc5_live_defl_mm,
    shell_elems = CASE WHEN excluded.shell_elems > 0 THEN excluded.shell_elems ELSE fea_samples.shell_elems END,
    shell_mass_kg = CASE WHEN excluded.shell_mass_kg > 0 THEN excluded.shell_mass_kg ELSE fea_samples.shell_mass_kg END,
    shell_allow_mpa = CASE WHEN excluded.shell_allow_mpa > 0 THEN excluded.shell_allow_mpa ELSE fea_samples.shell_allow_mpa END,
    shell_lc7_p35_mpa = CASE WHEN excluded.shell_lc7_p35_mpa > 0 THEN excluded.shell_lc7_p35_mpa ELSE fea_samples.shell_lc7_p35_mpa END,
    shell_lc7_p35_wrel_mm = CASE WHEN excluded.shell_lc7_p35_wrel_mm > 0 THEN excluded.shell_lc7_p35_wrel_mm ELSE fea_samples.shell_lc7_p35_wrel_mm END,
    shell_lc7_p17_mpa = CASE WHEN excluded.shell_lc7_p17_mpa > 0 THEN excluded.shell_lc7_p17_mpa ELSE fea_samples.shell_lc7_p17_mpa END,
    shell_lc7_p17_wrel_mm = CASE WHEN excluded.shell_lc7_p17_wrel_mm > 0 THEN excluded.shell_lc7_p17_wrel_mm ELSE fea_samples.shell_lc7_p17_wrel_mm END,
    shell_lc7_p11_mpa = CASE WHEN excluded.shell_lc7_p11_mpa > 0 THEN excluded.shell_lc7_p11_mpa ELSE fea_samples.shell_lc7_p11_mpa END,
    shell_lc7_p18_mpa = CASE WHEN excluded.shell_lc7_p18_mpa > 0 THEN excluded.shell_lc7_p18_mpa ELSE fea_samples.shell_lc7_p18_mpa END,
    shell_lc7_p16_mpa = CASE WHEN excluded.shell_lc7_p16_mpa > 0 THEN excluded.shell_lc7_p16_mpa ELSE fea_samples.shell_lc7_p16_mpa END,
    shell_lc7_passed = excluded.shell_lc7_passed,
    modal_f1_hz = CASE WHEN excluded.modal_f1_hz > 0 THEN excluded.modal_f1_hz ELSE fea_samples.modal_f1_hz END,
    modal_f2_hz = CASE WHEN excluded.modal_f2_hz > 0 THEN excluded.modal_f2_hz ELSE fea_samples.modal_f2_hz END,
    modal_f3_hz = CASE WHEN excluded.modal_f3_hz > 0 THEN excluded.modal_f3_hz ELSE fea_samples.modal_f3_hz END,
    fatigue_class = CASE WHEN excluded.fatigue_k3 > 0 THEN excluded.fatigue_class ELSE fea_samples.fatigue_class END,
    fatigue_k3 = CASE WHEN excluded.fatigue_k3 > 0 THEN excluded.fatigue_k3 ELSE fea_samples.fatigue_k3 END,
    fatigue_k4 = CASE WHEN excluded.fatigue_k4 > 0 THEN excluded.fatigue_k4 ELSE fea_samples.fatigue_k4 END,
    fatigue_delta_s_mpa = CASE WHEN excluded.fatigue_delta_s_mpa > 0 THEN excluded.fatigue_delta_s_mpa ELSE fea_samples.fatigue_delta_s_mpa END,
    fatigue_domain = CASE WHEN excluded.fatigue_domain <> '' THEN excluded.fatigue_domain ELSE fea_samples.fatigue_domain END,
    overturning_k1 = CASE WHEN excluded.overturning_k1 > 0 THEN excluded.overturning_k1 ELSE fea_samples.overturning_k1 END,
    overturning_k2 = CASE WHEN excluded.overturning_k2 > 0 THEN excluded.overturning_k2 ELSE fea_samples.overturning_k2 END,
    light_rail_kn = excluded.light_rail_kn,
    buck_g2_eta_pct = excluded.buck_g2_eta_pct,
    buck_g3_eta_pct = excluded.buck_g3_eta_pct,
    safety_passed = excluded.safety_passed,
    cost_rmb = CASE WHEN excluded.cost_rmb > 0 THEN excluded.cost_rmb ELSE fea_samples.cost_rmb END,
    compliance_passed = excluded.compliance_passed,
    compliance_verdict = excluded.compliance_verdict,
    elapsed_ms = CASE WHEN excluded.elapsed_ms > 0 THEN excluded.elapsed_ms ELSE fea_samples.elapsed_ms END,
    case_label = CASE WHEN excluded.case_dir <> '' THEN excluded.case_label ELSE fea_samples.case_label END,
    created_at_utc = CASE WHEN excluded.case_dir <> '' THEN excluded.created_at_utc ELSE fea_samples.created_at_utc END,
    case_dir = CASE WHEN excluded.case_dir <> '' THEN excluded.case_dir ELSE fea_samples.case_dir END,
    contour_disp_path = CASE WHEN excluded.contour_disp_path <> '' THEN excluded.contour_disp_path ELSE fea_samples.contour_disp_path END,
    contour_stress_path = CASE WHEN excluded.contour_stress_path <> '' THEN excluded.contour_stress_path ELSE fea_samples.contour_stress_path END,
    contour_lc7_path = CASE WHEN excluded.contour_lc7_path <> '' THEN excluded.contour_lc7_path ELSE fea_samples.contour_lc7_path END;
""";
            BindSampleParams(cmd, sample);
            cmd.ExecuteNonQuery();

            using var idCmd = conn.CreateCommand();
            idCmd.Transaction = tx;
            idCmd.CommandText = "SELECT id FROM fea_samples WHERE param_fingerprint = $fp;";
            idCmd.Parameters.AddWithValue("$fp", sample.ParamFingerprint);
            var sampleId = Convert.ToInt64(idCmd.ExecuteScalar(), CultureInfo.InvariantCulture);
            sample.Id = sampleId;

            if (hotspots is { Count: > 0 })
            {
                using var del = conn.CreateCommand();
                del.Transaction = tx;
                del.CommandText = "DELETE FROM fea_fatigue_hotspots WHERE sample_id = $sid;";
                del.Parameters.AddWithValue("$sid", sampleId);
                del.ExecuteNonQuery();

                foreach (var h in hotspots)
                {
                    using var ins = conn.CreateCommand();
                    ins.Transaction = tx;
                    ins.CommandText = """
INSERT INTO fea_fatigue_hotspots(
    sample_id, domain_id, domain_name, elem_id, location_mm,
    sigma_min_mpa, sigma_max_mpa, delta_sigma_mpa, stress_ratio_r, nf_k3, nf_k4, life_text_k4
) VALUES (
    $sid, $did, $dnm, $eid, $loc, $smin, $smax, $ds, $r, $k3, $k4, $life
);
""";
                    ins.Parameters.AddWithValue("$sid", sampleId);
                    ins.Parameters.AddWithValue("$did", h.DomainId);
                    ins.Parameters.AddWithValue("$dnm", h.DomainName);
                    ins.Parameters.AddWithValue("$eid", h.ControllingElementId);
                    ins.Parameters.AddWithValue("$loc", h.ControllingLocationMm);
                    ins.Parameters.AddWithValue("$smin", h.SigmaMinMpa);
                    ins.Parameters.AddWithValue("$smax", h.SigmaMaxMpa);
                    ins.Parameters.AddWithValue("$ds", h.DeltaSigmaMpa);
                    ins.Parameters.AddWithValue("$r", h.StressRatioR);
                    ins.Parameters.AddWithValue("$k3", h.SafetyFactorK3);
                    ins.Parameters.AddWithValue("$k4", h.SafetyFactorK4);
                    ins.Parameters.AddWithValue("$life", h.LifeTextK4);
                    ins.ExecuteNonQuery();
                }
            }

            tx.Commit();
            Interlocked.Increment(ref _feaSamplesRevision);
            sample.Id = sampleId;
        }

        NotifyDataChanged();
        return sample.Id;
    }

    /// <summary>
    /// Converts a completed FiveDomainVerificationReport into a canonical FeaSampleRecord,
    /// upserts it + its 6-domain fatigue hotspots, and optionally logs surrogate prediction vs actual error.
    /// </summary>
    public long RecordVerificationReport(
        FiveDomainVerificationReport report,
        string sourceKind = "ansys_live",
        string projectId = "",
        FiveDomainSurrogatePrediction? preSolveSurrogatePrediction = null,
        int trainingSampleCountBefore = 0)
    {
        ArgumentNullException.ThrowIfNull(report);
        if (!report.Succeeded || report.IsFromCache || report.MassTotalKg <= 100.0)
        {
            return 0;
        }

        var t = report.TargetParameters;
        var sample = new FeaSampleRecord
        {
            ParamFingerprint = ComputeParameterFingerprint(t, report.CorrosionLevel, FiveDomainApdlVerificationService.ReviewedTemplateSha256),
            SourceKind = sourceKind,
            ProjectId = projectId,
            CaseLabel = report.CaseLabel,
            SchemeLabel = report.SchemeLabel,
            ScenarioTag = report.ScenarioTag,
            TemplateSha256 = FiveDomainApdlVerificationService.ReviewedTemplateSha256,
            UpperB = t.UpperB,
            UpperH = t.UpperH,
            UpperT = t.UpperT,
            LowerB = t.LowerB,
            LowerH = t.LowerH,
            LowerT = t.LowerT,
            Col70T = t.Col70T,
            WebT = t.WebT,
            TowerT = t.TowerT,
            PlateMidT = t.PlateMidT,
            PlateIncT = t.PlateIncT,
            PlateKickT = t.EffectivePlateKickT,
            PortalTf = t.PortalTf,
            PortalTw = t.PortalTw,
            GuardrailB = t.GuardrailB,
            GuardrailT = t.GuardrailT,
            FlangeT = t.FlangeT,
            TrussMaterialCode = t.TrussMaterialCode,
            PortalMaterialCode = t.PortalMaterialCode,
            GuardrailMaterialCode = string.IsNullOrWhiteSpace(t.GuardrailMaterialCode) ? t.TrussMaterialCode : t.GuardrailMaterialCode,
            PlateMaterialCode = t.EffectivePlateMaterialCode,
            PlateMatRatio = t.PlateMatRatio,
            RatedLiveLoadKg = t.RatedLiveLoadKg,
            WindPressurePa = t.WindPressurePa <= 0 ? 125.0 : t.WindPressurePa,
            StandingLoadN = t.StandingLoadN <= 100 ? 3500.0 : t.StandingLoadN,
            CorrosionLevel = report.CorrosionLevel,
            FatigueWorkClass = FatigueAndModalEvaluationService.NormalizeWorkClass(
                !string.IsNullOrWhiteSpace(report.FatigueReport?.WorkClass) ? report.FatigueReport.WorkClass : report.RequestedFatigueWorkClass),
            MassTotalKg = report.MassTotalKg,
            DeltaMassKg = report.DeltaMassKg,
            DeltaMassPct = report.DeltaMassPct,
            MassSteelKg = report.MassSteelKg,
            MassPlateKg = report.MassPlateKg,
            MassPortalKg = report.MassPortalKg,
            MassGuardrailKg = report.MassGuardrailKg,
            MassVehicleKg = report.MassVehicleKg,
            Lc1StressMpa = report.Lc1StressMpa,
            Lc1EtaPct = report.Lc1EtaPct,
            Lc1DeflectionMm = report.Lc1DeflectionMm,
            Lc2StressMpa = report.Lc2StressMpa,
            Lc2EtaPct = report.Lc2EtaPct,
            Lc2DeflectionMm = report.Lc2DeflectionMm,
            Lc2WindSwayMm = report.Lc2WindSwayMm,
            Lc3StressMpa = report.Lc3StressMpa,
            Lc3DeflectionMm = report.Lc3DeflectionMm,
            Lc4StressMpa = report.Lc4StressMpa,
            Lc4EtaPct = report.Lc4EtaPct,
            Lc4DeflectionMm = report.Lc4DeflectionMm,
            Lc5LiveDeflectionMm = report.Lc5LiveDeflectionMm,
            Lc1G1StressMpa = report.Lc1G1StressMpa,
            Lc1G2StressMpa = report.Lc1G2StressMpa,
            Lc1G2CStressMpa = report.Lc1G2CStressMpa,
            Lc1G3StressMpa = report.Lc1G3StressMpa,
            Lc1G4StressMpa = report.Lc1G4StressMpa,
            Lc2G1StressMpa = report.Lc2G1StressMpa,
            Lc2G2StressMpa = report.Lc2G2StressMpa,
            Lc2G2CStressMpa = report.Lc2G2CStressMpa,
            Lc2G3StressMpa = report.Lc2G3StressMpa,
            Lc2G4StressMpa = report.Lc2G4StressMpa,
            PortalStressLc1Mpa = report.PortalStressLc1Mpa,
            PortalStressLc2Mpa = report.PortalStressLc2Mpa,
            PortalStressLc4Mpa = report.PortalStressLc4Mpa,
            ShellElementCount = report.ShellElementCount,
            ShellMassKg = report.ShellMassKg,
            ShellAllowableMpa = report.ShellAllowableMpa,
            ShellLc1P35StressMpa = report.ShellLc1P35StressMpa,
            ShellLc7P35StressMpa = report.ShellLc7P35StressMpa,
            ShellLc7P35WrelMm = report.ShellLc7P35WrelMm,
            ShellLc7P17StressMpa = report.ShellLc7P17StressMpa,
            ShellLc7P17WrelMm = report.ShellLc7P17WrelMm,
            ShellLc7P11StressMpa = report.ShellLc7P11StressMpa,
            ShellLc7P18StressMpa = report.ShellLc7P18StressMpa,
            ShellLc7P16StressMpa = report.ShellLc7P16StressMpa,
            ShellLc7Passed = report.ShellLc7Passed,
            ModalF1Hz = report.ModalFrequenciesHz is { Count: > 0 } ? report.ModalFrequenciesHz[0] : 0.0,
            ModalF2Hz = report.ModalFrequenciesHz is { Count: > 1 } ? report.ModalFrequenciesHz[1] : 0.0,
            ModalF3Hz = report.ModalFrequenciesHz is { Count: > 2 } ? report.ModalFrequenciesHz[2] : 0.0,
            FatigueMinK3 = report.FatigueReport?.MinSafetyFactorK3 ?? 0.0,
            FatigueMinK4 = report.FatigueReport?.MinSafetyFactorK4 ?? 0.0,
            FatigueMaxDeltaSigmaMpa = report.FatigueReport?.MaxDeltaSigmaMpa ?? 0.0,
            FatigueControllingDomain = report.FatigueReport?.ControllingDomain?.DomainName ?? string.Empty,
            OverturningK1 = report.SafetyAudit?.KOverturningCase1 ?? 0.0,
            OverturningK2 = report.SafetyAudit?.KOverturningCase2 ?? 0.0,
            LightRailReactionKn = report.SafetyAudit?.LightRailReactionKn ?? 0.0,
            BucklingG2EtaPct = report.SafetyAudit?.LowerChordBucklingEtaPct ?? 0.0,
            BucklingG3EtaPct = report.SafetyAudit?.WebBucklingEtaPct ?? 0.0,
            WholeVehicleSafetyPassed = report.SafetyAudit?.OverallHardPassed ?? true,
            EstimatedVehicleCostRmb = report.EstimatedVehicleCostRmb,
            CompliancePassed = report.CompliancePassed,
            ComplianceVerdict = report.ComplianceVerdict,
            ElapsedMs = report.ElapsedMs,
            CaseDirectory = report.CaseDirectory,
            ContourDispPath = report.ContourDisplacementSourcePath,
            ContourStressPath = report.ContourStressSourcePath,
            ContourWalkwayLc7Path = report.ContourWalkwayLc7SourcePath,
            CreatedAtUtc = report.CompletedAt?.UtcDateTime ?? DateTime.UtcNow
        };

        var hotspots = report.FatigueReport?.Domains.Select(d => new FeaFatigueHotspotRecord
        {
            DomainId = d.DomainId,
            DomainName = d.DomainName,
            ControllingElementId = d.ControllingElementId ?? 0,
            ControllingLocationMm = d.ControllingLocationMm ?? string.Empty,
            SigmaMinMpa = d.SigmaMinMpa,
            SigmaMaxMpa = d.SigmaMaxMpa,
            DeltaSigmaMpa = d.DeltaSigmaMpa,
            StressRatioR = d.StressRatioR,
            SafetyFactorK3 = d.SafetyFactorK3,
            SafetyFactorK4 = d.SafetyFactorK4,
            LifeTextK4 = d.FormatLifeText(d.EstimatedCyclesK4)
        }).ToList();

        var sampleId = UpsertFeaSample(sample, hotspots);

        if (preSolveSurrogatePrediction is not null && sampleId > 0)
        {
            var actualLc7 = Math.Max(report.ShellLc7P35StressMpa, report.ShellLc7P17StressMpa);
            var predLc7 = preSolveSurrogatePrediction.WalkwayEvaluation.GoverningStressMpa;
            RecordSurrogateCalibrationLog(new SurrogateCalibrationLogRecord
            {
                SampleId = sampleId,
                TrainingSampleCount = trainingSampleCountBefore,
                TrussMaterialCode = t.TrussMaterialCode,
                PredMassKg = preSolveSurrogatePrediction.MassTotalKg,
                ActualMassKg = report.MassTotalKg,
                PredLc2StressMpa = preSolveSurrogatePrediction.Lc2StressMpa,
                ActualLc2StressMpa = report.Lc2StressMpa,
                PredLc2DeflMm = preSolveSurrogatePrediction.Lc2DeflectionMm,
                ActualLc2DeflMm = report.Lc2DeflectionMm,
                PredLc7StressMpa = predLc7,
                ActualLc7StressMpa = actualLc7,
                ErrMassPct = ComputeRelErrPct(preSolveSurrogatePrediction.MassTotalKg, report.MassTotalKg),
                ErrLc2StressPct = ComputeRelErrPct(preSolveSurrogatePrediction.Lc2StressMpa, report.Lc2StressMpa),
                ErrLc2DeflPct = ComputeRelErrPct(preSolveSurrogatePrediction.Lc2DeflectionMm, report.Lc2DeflectionMm),
                ErrLc7Pct = actualLc7 > 1.0 ? ComputeRelErrPct(predLc7, actualLc7) : 0.0,
                CreatedAtUtc = DateTime.UtcNow
            });
        }

        return sampleId;
    }

    public static double ComputeRelErrPct(double predicted, double actual) =>
        Math.Abs(actual) < 1e-6 ? 0.0 : Math.Round((predicted - actual) / actual * 100.0, 3);

    public long RecordSurrogateCalibrationLog(SurrogateCalibrationLogRecord log)
    {
        ArgumentNullException.ThrowIfNull(log);
        lock (_sync)
        {
            using var conn = OpenConnection();
            using var cmd = conn.CreateCommand();
            cmd.CommandText = """
INSERT INTO surrogate_calibration_logs (
    sample_id, training_sample_count, truss_mat,
    pred_mass_kg, actual_mass_kg, pred_lc2_stress, actual_lc2_stress,
    pred_lc2_defl, actual_lc2_defl, pred_lc7_stress, actual_lc7_stress,
    err_mass_pct, err_lc2_stress_pct, err_lc2_defl_pct, err_lc7_pct, created_at_utc
) VALUES (
    $sid, $tcnt, $mat, $pm, $am, $ps, $as_, $pd, $ad, $p7, $a7, $em, $es, $ed, $e7, $ts
);
SELECT last_insert_rowid();
""";
            cmd.Parameters.AddWithValue("$sid", log.SampleId);
            cmd.Parameters.AddWithValue("$tcnt", log.TrainingSampleCount);
            cmd.Parameters.AddWithValue("$mat", log.TrussMaterialCode);
            cmd.Parameters.AddWithValue("$pm", log.PredMassKg);
            cmd.Parameters.AddWithValue("$am", log.ActualMassKg);
            cmd.Parameters.AddWithValue("$ps", log.PredLc2StressMpa);
            cmd.Parameters.AddWithValue("$as_", log.ActualLc2StressMpa);
            cmd.Parameters.AddWithValue("$pd", log.PredLc2DeflMm);
            cmd.Parameters.AddWithValue("$ad", log.ActualLc2DeflMm);
            cmd.Parameters.AddWithValue("$p7", log.PredLc7StressMpa);
            cmd.Parameters.AddWithValue("$a7", log.ActualLc7StressMpa);
            cmd.Parameters.AddWithValue("$em", log.ErrMassPct);
            cmd.Parameters.AddWithValue("$es", log.ErrLc2StressPct);
            cmd.Parameters.AddWithValue("$ed", log.ErrLc2DeflPct);
            cmd.Parameters.AddWithValue("$e7", log.ErrLc7Pct);
            cmd.Parameters.AddWithValue("$ts", log.CreatedAtUtc.ToString("O"));
            log.Id = Convert.ToInt64(cmd.ExecuteScalar(), CultureInfo.InvariantCulture);
        }

        NotifyDataChanged();
        return log.Id;
    }

    public long UpsertDesignCase(DesignCaseRecord designCase)
    {
        ArgumentNullException.ThrowIfNull(designCase);
        lock (_sync)
        {
            using var conn = OpenConnection();
            using var cmd = conn.CreateCommand();
            cmd.CommandText = """
INSERT INTO design_cases (
    case_code, title, scene_tags, project_id, release_tag, fea_sample_id,
    is_official_release, gates_passed_count, sw_mass_delta_pct, word_report_path, dwg_binder_path, notes, created_at_utc
) VALUES (
    $code, $title, $tags, $pid, $rtag, $sid, $off, $gates, $swd, $word, $dwg, $notes, $ts
)
ON CONFLICT(case_code) DO UPDATE SET
    title = excluded.title,
    scene_tags = excluded.scene_tags,
    project_id = CASE WHEN excluded.project_id <> '' THEN excluded.project_id ELSE design_cases.project_id END,
    release_tag = CASE WHEN excluded.release_tag <> '' THEN excluded.release_tag ELSE design_cases.release_tag END,
    fea_sample_id = COALESCE(excluded.fea_sample_id, design_cases.fea_sample_id),
    is_official_release = MAX(design_cases.is_official_release, excluded.is_official_release),
    gates_passed_count = MAX(design_cases.gates_passed_count, excluded.gates_passed_count),
    sw_mass_delta_pct = excluded.sw_mass_delta_pct,
    word_report_path = CASE WHEN excluded.word_report_path <> '' THEN excluded.word_report_path ELSE design_cases.word_report_path END,
    dwg_binder_path = CASE WHEN excluded.dwg_binder_path <> '' THEN excluded.dwg_binder_path ELSE design_cases.dwg_binder_path END,
    notes = excluded.notes;
SELECT id FROM design_cases WHERE case_code = $code;
""";
            cmd.Parameters.AddWithValue("$code", designCase.CaseCode);
            cmd.Parameters.AddWithValue("$title", designCase.Title);
            cmd.Parameters.AddWithValue("$tags", designCase.SceneTags);
            cmd.Parameters.AddWithValue("$pid", designCase.ProjectId);
            cmd.Parameters.AddWithValue("$rtag", designCase.ReleaseTag);
            cmd.Parameters.AddWithValue("$sid", designCase.FeaSampleId.HasValue ? designCase.FeaSampleId.Value : DBNull.Value);
            cmd.Parameters.AddWithValue("$off", 0); // Preserve existing archive metadata on conflict, never promote a case.
            cmd.Parameters.AddWithValue("$gates", designCase.GatesPassedCount);
            cmd.Parameters.AddWithValue("$swd", designCase.SwMassDeltaPct);
            cmd.Parameters.AddWithValue("$word", designCase.WordReportPath);
            cmd.Parameters.AddWithValue("$dwg", designCase.DwgBinderPath);
            cmd.Parameters.AddWithValue("$notes", designCase.Notes);
            cmd.Parameters.AddWithValue("$ts", designCase.CreatedAtUtc.ToString("O"));
            return Convert.ToInt64(cmd.ExecuteScalar(), CultureInfo.InvariantCulture);
        }
    }

    public long RecordOptimizationTrajectory(
        string projectId,
        LlmOptimizationTrajectoryRecord trajectory,
        bool usedExperienceMemory,
        long? finalSampleId,
        long totalElapsedMs = 0)
    {
        ArgumentNullException.ThrowIfNull(trajectory);
        long trajectoryIdResult;
        lock (_sync)
        {
            using var conn = OpenConnection();
            using var tx = conn.BeginTransaction();
            using var cmd = conn.CreateCommand();
            cmd.Transaction = tx;
            cmd.CommandText = """
INSERT INTO optimization_trajectories (
    project_id, user_goal, corrosion_level, max_rounds, actual_rounds, converged,
    used_experience_memory, final_sample_id, final_verdict, total_elapsed_ms, created_at_utc
) VALUES (
    $pid, $goal, $corr, $maxr, $actr, $conv, $mem, $fsid, $verd, $ems, $ts
);
SELECT last_insert_rowid();
""";
            var parsedCorr = (trajectory.CorrosionLevel ?? string.Empty).Contains("强", StringComparison.Ordinal)
                ? CorrosionEnvironmentLevel.Severe
                : (trajectory.CorrosionLevel ?? string.Empty).Contains("轻", StringComparison.Ordinal)
                    ? CorrosionEnvironmentLevel.Mild
                    : CorrosionEnvironmentLevel.Moderate;

            cmd.Parameters.AddWithValue("$pid", projectId ?? string.Empty);
            cmd.Parameters.AddWithValue("$goal", trajectory.UserGoal ?? string.Empty);
            cmd.Parameters.AddWithValue("$corr", (int)parsedCorr);
            cmd.Parameters.AddWithValue("$maxr", trajectory.MaxRounds);
            cmd.Parameters.AddWithValue("$actr", trajectory.Rounds.Count);
            cmd.Parameters.AddWithValue("$conv", trajectory.Converged ? 1 : 0);
            cmd.Parameters.AddWithValue("$mem", usedExperienceMemory ? 1 : 0);
            cmd.Parameters.AddWithValue("$fsid", finalSampleId.HasValue && finalSampleId.Value > 0 ? finalSampleId.Value : DBNull.Value);
            cmd.Parameters.AddWithValue("$verd", trajectory.FinalVerdict ?? string.Empty);
            cmd.Parameters.AddWithValue("$ems", totalElapsedMs);
            cmd.Parameters.AddWithValue("$ts", DateTime.UtcNow.ToString("O"));
            var trajId = Convert.ToInt64(cmd.ExecuteScalar(), CultureInfo.InvariantCulture);

            foreach (var r in trajectory.Rounds)
            {
                long? roundSampleId = null;
                if (r.ProposedParameters is not null)
                {
                    var fp = ComputeParameterFingerprint(r.ProposedParameters.ToParameterTarget(), parsedCorr);
                    using var findCmd = conn.CreateCommand();
                    findCmd.Transaction = tx;
                    findCmd.CommandText = "SELECT id FROM fea_samples WHERE param_fingerprint = $fp LIMIT 1;";
                    findCmd.Parameters.AddWithValue("$fp", fp);
                    var obj = findCmd.ExecuteScalar();
                    if (obj is not null && obj != DBNull.Value)
                    {
                        roundSampleId = Convert.ToInt64(obj, CultureInfo.InvariantCulture);
                    }
                }

                using var rcmd = conn.CreateCommand();
                rcmd.Transaction = tx;
                rcmd.CommandText = """
INSERT INTO optimization_rounds (
    trajectory_id, round_number, params_json, thought, guardrail_passed_initially, self_corrected,
    guardrail_violations, fea_sample_id, contour_observation, llm_reflection, llm_converged, ansys_elapsed_ms
) VALUES (
    $tid, $rn, $pjson, $th, $gpass, $scorr, $gviol, $sid, $cobs, $refl, $lconv, $ems
);
""";
                rcmd.Parameters.AddWithValue("$tid", trajId);
                rcmd.Parameters.AddWithValue("$rn", r.RoundNumber);
                rcmd.Parameters.AddWithValue("$pjson", r.ProposedParameters is not null ? JsonSerializer.Serialize(r.ProposedParameters) : string.Empty);
                rcmd.Parameters.AddWithValue("$th", r.Thought ?? string.Empty);
                rcmd.Parameters.AddWithValue("$gpass", r.GuardrailPassedInitially ? 1 : 0);
                rcmd.Parameters.AddWithValue("$scorr", r.SelfCorrectedByLlm ? 1 : 0);
                rcmd.Parameters.AddWithValue("$gviol", r.GuardrailFeedbackNotes is { Count: > 0 } ? string.Join("；", r.GuardrailFeedbackNotes) : string.Empty);
                rcmd.Parameters.AddWithValue("$sid", roundSampleId.HasValue ? roundSampleId.Value : DBNull.Value);
                rcmd.Parameters.AddWithValue("$cobs", r.ContourObservation ?? string.Empty);
                rcmd.Parameters.AddWithValue("$refl", r.LlmReflection ?? string.Empty);
                rcmd.Parameters.AddWithValue("$lconv", r.LlmConverged ? 1 : 0);
                rcmd.Parameters.AddWithValue("$ems", 0);
                rcmd.ExecuteNonQuery();
            }

            tx.Commit();
            trajectoryIdResult = trajId;
        }

        NotifyDataChanged();
        return trajectoryIdResult;
    }

    public long RecordCadSyncAudit(CadSyncAuditRecord audit)
    {
        ArgumentNullException.ThrowIfNull(audit);
        lock (_sync)
        {
            using var conn = OpenConnection();
            using var cmd = conn.CreateCommand();
            cmd.CommandText = """
INSERT INTO cad_sync_audits (
    project_id, scheme_label, affected_parts, affected_dims, succeeded, rolled_back,
    sw_mass_kg, apdl_mass_kg, mass_delta_pct, rebuild_errors, rebuild_warnings, elapsed_ms, created_at_utc
) VALUES (
    $pid, $slbl, $ap, $ad, $suc, $rb, $swm, $apdlm, $dpct, $rerr, $rwarn, $ems, $ts
);
SELECT last_insert_rowid();
""";
            cmd.Parameters.AddWithValue("$pid", audit.ProjectId);
            cmd.Parameters.AddWithValue("$slbl", audit.SchemeLabel);
            cmd.Parameters.AddWithValue("$ap", audit.AffectedParts);
            cmd.Parameters.AddWithValue("$ad", audit.AffectedDims);
            cmd.Parameters.AddWithValue("$suc", audit.Succeeded ? 1 : 0);
            cmd.Parameters.AddWithValue("$rb", audit.RolledBack ? 1 : 0);
            cmd.Parameters.AddWithValue("$swm", audit.SwMassKg);
            cmd.Parameters.AddWithValue("$apdlm", audit.ApdlMassKg);
            cmd.Parameters.AddWithValue("$dpct", audit.MassDeltaPct);
            cmd.Parameters.AddWithValue("$rerr", audit.RebuildErrors);
            cmd.Parameters.AddWithValue("$rwarn", audit.RebuildWarnings);
            cmd.Parameters.AddWithValue("$ems", audit.ElapsedMs);
            cmd.Parameters.AddWithValue("$ts", audit.CreatedAtUtc.ToString("O"));
            return Convert.ToInt64(cmd.ExecuteScalar(), CultureInfo.InvariantCulture);
        }
    }

    private static bool HasEnoughPure4DSamples(SqliteConnection conn, int minCount = 3)
    {
        using var c = conn.CreateCommand();
        c.CommandText = $"SELECT COUNT(*) FROM fea_samples WHERE {Pure4DSqlPredicate};";
        var count = Convert.ToInt32(c.ExecuteScalar(), CultureInfo.InvariantCulture);
        return count >= minCount;
    }

    /// <summary>
    /// Loop 2: Returns real ANSYS samples matching the same truss material family for IDW local residual calibration.
    /// Automatically isolates legacy beam-only records whenever Pure-4D verified samples exist.
    /// </summary>
    public IReadOnlyList<FeaSampleRecord> QuerySamplesForIdwCalibration(string trussMaterialCode, int maxCandidates = 60)
    {
        var reqMat = VehicleMaterialCatalogService.GetMaterial(trussMaterialCode, "Q355B");
        lock (_sync)
        {
            var list = new List<FeaSampleRecord>();
            using var conn = OpenConnection();
            var pureFilter = HasEnoughPure4DSamples(conn, 3) ? $" AND {Pure4DSqlPredicate}" : string.Empty;
            using var cmd = conn.CreateCommand();
            cmd.CommandText = $"""
SELECT * FROM fea_samples
WHERE mass_total_kg > 500 AND lc2_stress_mpa > 5 AND lc2_defl_mm > 1{pureFilter}
ORDER BY CASE WHEN UPPER(truss_mat) = UPPER($mat) THEN 0 ELSE 1 END,
         CASE source_kind WHEN 'ansys_live' THEN 0 WHEN 'lhs_doe' THEN 1 WHEN 'ansys_backfill' THEN 2 ELSE 3 END,
         created_at_utc DESC
LIMIT $lim;
""";
            cmd.Parameters.AddWithValue("$mat", reqMat.Code);
            cmd.Parameters.AddWithValue("$lim", Math.Clamp(maxCandidates, 5, 200));
            using var r = cmd.ExecuteReader();
            while (r.Read())
            {
                var sample = ReadFeaSample(r);
                var sampleMat = VehicleMaterialCatalogService.GetMaterial(sample.TrussMaterialCode, "Q355B");
                if (string.Equals(sampleMat.Family, reqMat.Family, StringComparison.OrdinalIgnoreCase))
                {
                    list.Add(sample);
                }
            }
            return list;
        }
    }

    /// <summary>
    /// Fast zero-SQL O(1) revision token for invalidating in-memory PI-GP Cholesky caches whenever FEA samples change.
    /// Tracks in-process mutations atomically and refreshes external file-write timestamps at most once every 2 seconds.
    /// </summary>
    public string GetFeaSamplesRevisionToken()
    {
        var rev = Interlocked.Read(ref _feaSamplesRevision);
        var nowMs = Environment.TickCount64;
        var lastCheck = Interlocked.Read(ref _lastDbStampCheckTickMs);
        var stamp = Interlocked.Read(ref _lastDbStampTicks);
        if (lastCheck == 0 || nowMs - lastCheck > 2000)
        {
            try
            {
                stamp = File.Exists(_dbPath) ? File.GetLastWriteTimeUtc(_dbPath).Ticks : 0L;
            }
            catch
            {
                stamp = 0L;
            }
            Interlocked.Exchange(ref _lastDbStampTicks, stamp);
            Interlocked.Exchange(ref _lastDbStampCheckTickMs, nowMs);
        }
        return $"{rev}:{stamp}";
    }

    /// <summary>
    /// Returns verified FEA samples for Physics-Informed Gaussian Process (PI-GP) residual training.
    /// Queries up to a generous recency-first pool (id DESC) so newly inserted samples past 400 rows
    /// are never silently dropped before template/quality/diversity selection; final selection is sorted
    /// deterministically by id ASC inside PI-GP for reproducible Cholesky factorization.
    /// </summary>
    public IReadOnlyList<FeaSampleRecord> QuerySamplesForGpTraining(int maxSamples = 400)
    {
        lock (_sync)
        {
            var list = new List<FeaSampleRecord>();
            using var conn = OpenConnection();
            using var cmd = conn.CreateCommand();
            var fetchCap = Math.Clamp(Math.Max(maxSamples * 10, 4000), 100, 20000);
            cmd.CommandText = """
SELECT * FROM fea_samples
WHERE mass_total_kg > 500 AND lc2_stress_mpa > 5 AND lc2_defl_mm > 1
ORDER BY id DESC
LIMIT $lim;
""";
            cmd.Parameters.AddWithValue("$lim", fetchCap);
            using var r = cmd.ExecuteReader();
            while (r.Read())
            {
                list.Add(ReadFeaSample(r));
            }
            // Return in deterministic id ASC order for callers expecting chronological order
            list.Reverse();
            return list;
        }
    }

    /// <summary>
    /// Loop 3: Case-Based Reasoning (CBR) weighted multi-feature similarity retrieval across design cases &amp; FEA samples.
    /// </summary>
    public IReadOnlyList<CbrCaseMatch> RetrieveSimilarCases(
        ParsedEngineeringDemand demand,
        FiveDomainStateRecord? currentState = null,
        int topK = 3,
        bool compliantOnly = true)
    {
        var liveLoad = demand.TargetRatedLiveLoadKg > 100.0
            ? demand.TargetRatedLiveLoadKg
            : (currentState?.RatedLiveLoadKg > 100.0 ? currentState.RatedLiveLoadKg : 1600.0);
        var windPa = currentState is { WindPressurePa: > 10.0 } ? currentState.WindPressurePa : 125.0;
        var trussCode = currentState?.TrussMaterialCode ?? "Q355B";
        var plateCode = currentState?.EffectivePlateMaterialCode ?? "Q355B";
        return RetrieveSimilarCasesCore(
            liveLoad,
            windPa,
            demand.CorrosionLevel,
            trussCode,
            plateCode,
            demand.PrimaryPerspective,
            topK,
            compliantOnly);
    }

    public IReadOnlyList<CbrCaseMatch> RetrieveSimilarCasesCore(
        double targetLiveLoadKg,
        double targetWindPa,
        CorrosionEnvironmentLevel targetCorrosion,
        string targetTrussMatCode,
        string targetPlateMatCode,
        DesignDemandPerspective objective = DesignDemandPerspective.Lightweighting,
        int topK = 3,
        bool compliantOnly = true)
    {
        var reqTruss = VehicleMaterialCatalogService.GetMaterial(targetTrussMatCode, "Q355B");
        var reqPlate = VehicleMaterialCatalogService.GetMaterial(targetPlateMatCode, "Q355B");

        var usePure4D = false;
        lock (_sync)
        {
            using var chkConn = OpenConnection();
            usePure4D = HasEnoughPure4DSamples(chkConn, 3);
        }

        var samples = QuerySamples(new FeaSampleQueryFilter
        {
            CompliantOnly = compliantOnly,
            Pure4DOnly = usePure4D,
            Limit = 200
        });

        var casesBySampleId = QueryDesignCases(200)
            .Where(c => c.FeaSampleId.HasValue)
            .GroupBy(c => c.FeaSampleId!.Value)
            .ToDictionary(g => g.Key, g => g.First());

        var scored = new List<CbrCaseMatch>();
        foreach (var s in samples)
        {
            if (s.MassTotalKg <= 500) continue;
            var sTruss = VehicleMaterialCatalogService.GetMaterial(s.TrussMaterialCode, "Q355B");
            var sPlate = VehicleMaterialCatalogService.GetMaterial(s.PlateMaterialCode, "Q355B");

            var dLoad = Math.Abs(s.RatedLiveLoadKg - targetLiveLoadKg) / 1200.0;
            var dWind = Math.Abs((s.WindPressurePa <= 0 ? 125.0 : s.WindPressurePa) - targetWindPa) / 160.0;
            var dCorr = Math.Abs((int)s.CorrosionLevel - (int)targetCorrosion) / 2.0;
            var dTruss = string.Equals(sTruss.Code, reqTruss.Code, StringComparison.OrdinalIgnoreCase)
                ? 0.0
                : (string.Equals(sTruss.Family, reqTruss.Family, StringComparison.OrdinalIgnoreCase) ? 0.35 : 1.0);
            var dPlate = string.Equals(sPlate.Code, reqPlate.Code, StringComparison.OrdinalIgnoreCase)
                ? 0.0
                : (string.Equals(sPlate.Family, reqPlate.Family, StringComparison.OrdinalIgnoreCase) ? 0.35 : 0.85);

            var dObj = objective switch
            {
                DesignDemandPerspective.Lightweighting => Math.Clamp((s.MassTotalKg - 3600.0) / 3000.0, 0.0, 1.0),
                DesignDemandPerspective.StiffnessAndWind => Math.Clamp(s.Lc2DeflectionMm / 25.0, 0.0, 1.0),
                DesignDemandPerspective.StrengthAndLoadUpgrade => Math.Clamp(s.Lc2EtaPct / 100.0, 0.0, 1.0),
                _ => 0.25
            };

            var weightedDist =
                0.30 * dLoad +
                0.22 * dWind +
                0.16 * dCorr +
                0.18 * dTruss +
                0.08 * dPlate +
                0.06 * dObj;

            var similarity = Math.Round(100.0 * Math.Exp(-1.45 * weightedDist), 1);
            casesBySampleId.TryGetValue(s.Id, out var caseMeta);

            var reasons = new List<string>();
            if (dLoad < 0.15) reasons.Add($"活载匹配({s.RatedLiveLoadKg:0}kg)");
            if (dWind < 0.20) reasons.Add($"风压匹配({s.WindPressurePa:0}Pa)");
            if (dTruss < 0.05) reasons.Add($"同材({s.TrussMaterialCode})");
            else if (dTruss < 0.5) reasons.Add($"同族({sTruss.Family})");
            if (caseMeta is { HasLegacyArchiveFlag: true }) reasons.Add("历史归档，仅供研究参考");
            if (reasons.Count == 0) reasons.Add($"综合工况相似度 {similarity:0.0}%");

            scored.Add(new CbrCaseMatch(s, caseMeta, similarity, string.Join(" · ", reasons)));
        }

        return scored
            .OrderByDescending(m => m.SimilarityPct)
            .ThenBy(m => m.Sample.MassTotalKg)
            .Take(Math.Max(1, topK))
            .ToArray();
    }

    /// <summary>
    /// Loop 4: Builds cross-project positive benchmarks (Top-2 CBR compliant) and negative lessons
    /// (historical non-compliant FEA runs + past ReAct guardrail violations) for Round 1 LLM prompt injection.
    /// </summary>
    public ReActExperienceMemoryResult BuildReActExperienceMemory(
        string userGoal,
        FiveDomainStateRecord currentState,
        CorrosionEnvironmentLevel corrosion)
    {
        var demand = IntelligentDesignPlannerService.ParseDemand(userGoal);
        var liveLoad = demand.TargetRatedLiveLoadKg > 100.0 ? demand.TargetRatedLiveLoadKg : currentState.RatedLiveLoadKg;
        var windPa = currentState.WindPressurePa <= 0 ? 125.0 : currentState.WindPressurePa;

        var positives = RetrieveSimilarCasesCore(
            liveLoad,
            windPa,
            corrosion,
            currentState.TrussMaterialCode,
            currentState.EffectivePlateMaterialCode,
            demand.PrimaryPerspective == DesignDemandPerspective.None ? DesignDemandPerspective.Lightweighting : demand.PrimaryPerspective,
            topK: 2,
            compliantOnly: true);

        var negatives = new List<string>();
        lock (_sync)
        {
            using var conn = OpenConnection();
            var pureNegFilter = HasEnoughPure4DSamples(conn, 3) ? $" AND {Pure4DSqlPredicate}" : string.Empty;
            // 1. Historical non-compliant real FEA samples (isolated to Pure-4D when available)
            using (var cmd = conn.CreateCommand())
            {
                cmd.CommandText = $"""
SELECT scheme_label, truss_mat, plate_mat, upper_b, upper_h, upper_t, plate_mid_t, live_load_kg, wind_pa,
       mass_total_kg, lc2_stress_mpa, lc2_defl_mm, shell_lc7_passed, safety_passed, compliance_verdict
FROM fea_samples
WHERE compliance_passed = 0{pureNegFilter}
ORDER BY CASE WHEN UPPER(truss_mat) = UPPER($mat) THEN 0 ELSE 1 END, created_at_utc DESC
LIMIT 2;
""";
                cmd.Parameters.AddWithValue("$mat", currentState.TrussMaterialCode);
                using var r = cmd.ExecuteReader();
                while (r.Read())
                {
                    var lbl = r.GetString(0);
                    var tm = r.GetString(1);
                    var pm = r.GetString(2);
                    var ub = r.GetDouble(3);
                    var uh = r.GetDouble(4);
                    var ut = r.GetDouble(5);
                    var pmt = r.GetDouble(6);
                    var ll = r.GetDouble(7);
                    var wp = r.GetDouble(8);
                    var lc2s = r.GetDouble(10);
                    var lc2u = r.GetDouble(11);
                    var verd = r.GetString(14);
                    negatives.Add($"历史失败算例「{lbl}」（{tm}/{pm}，上弦 {ub:0.#}×{uh:0.#}×{ut:0.#}，走道板 {pmt:0.#}mm，活载 {ll:0}kg/风压 {wp:0}Pa）：LC2={lc2s:0.0} MPa / {lc2u:0.00} mm，失败原因：{verd}。请首轮主动规避。");
                }
            }

            // 2. Historical ReAct guardrail violation lessons
            if (negatives.Count < 2)
            {
                using var cmd = conn.CreateCommand();
                cmd.CommandText = """
SELECT guardrail_violations, round_number
FROM optimization_rounds
WHERE guardrail_passed_initially = 0 AND guardrail_violations <> ''
ORDER BY id DESC
LIMIT 2;
""";
                using var r = cmd.ExecuteReader();
                while (r.Read() && negatives.Count < 2)
                {
                    var viol = r.GetString(0);
                    if (!string.IsNullOrWhiteSpace(viol))
                    {
                        negatives.Add($"历史 ReAct 护栏拦截教训：{viol}（切勿在首轮再次触发同类越界）。");
                    }
                }
            }
        }

        var sb = new StringBuilder();
        if (positives.Count > 0 || negatives.Count > 0)
        {
            sb.AppendLine("【本地 SQLite 工程经验数据库 · 跨项目正/负向先验记忆（仅用于冷启动加速，仍须结合当前工况自主权衡）】");
            if (positives.Count > 0)
            {
                sb.AppendLine("- ✅ 相似成功标杆案例（CBR 检索 Top-2）：");
                foreach (var p in positives)
                {
                    var s = p.Sample;
                    sb.AppendLine($"  * [相似度 {p.SimilarityPct:0.0}% · {p.MatchRationale}] {s.SchemeLabel}：{s.CompactSpecLine} | 主材 {s.TrussMaterialCode} | 实算总重 {s.MassTotalKg:0.0} kg，LC2 {s.Lc2StressMpa:0.0} MPa / {s.Lc2DeflectionMm:0.00} mm，风摆 {s.Lc2WindSwayMm:0.00} mm。");
                }
            }
            if (negatives.Count > 0)
            {
                sb.AppendLine("- ⚠️ 历史失败与护栏教训（避坑提醒）：");
                foreach (var n in negatives)
                {
                    sb.AppendLine($"  * {n}");
                }
            }
        }

        return new ReActExperienceMemoryResult(positives, negatives, sb.ToString().TrimEnd());
    }

    public IReadOnlyList<FeaSampleRecord> QuerySamples(FeaSampleQueryFilter? filter = null)
    {
        filter ??= new FeaSampleQueryFilter();
        lock (_sync)
        {
            var list = new List<FeaSampleRecord>();
            using var conn = OpenConnection();
            using var cmd = conn.CreateCommand();
            var where = new List<string> { "1=1" };
            if (!string.IsNullOrWhiteSpace(filter.MaterialFilter) &&
                !string.Equals(filter.MaterialFilter, "全部", StringComparison.OrdinalIgnoreCase))
            {
                where.Add("(UPPER(truss_mat) = UPPER($mat) OR UPPER(plate_mat) = UPPER($mat))");
                cmd.Parameters.AddWithValue("$mat", filter.MaterialFilter.Trim());
            }

            if (!string.IsNullOrWhiteSpace(filter.SourceKindFilter) &&
                !string.Equals(filter.SourceKindFilter, "全部", StringComparison.OrdinalIgnoreCase))
            {
                where.Add("source_kind = $src");
                cmd.Parameters.AddWithValue("$src", filter.SourceKindFilter.Trim());
            }

            if (filter.CompliantOnly)
            {
                where.Add("compliance_passed = 1");
            }

            if (filter.Pure4DOnly)
            {
                where.Add(Pure4DSqlPredicate);
            }

            if (filter.MinLiveLoadKg.HasValue)
            {
                where.Add("live_load_kg >= $minl");
                cmd.Parameters.AddWithValue("$minl", filter.MinLiveLoadKg.Value);
            }

            if (filter.MaxLiveLoadKg.HasValue)
            {
                where.Add("live_load_kg <= $maxl");
                cmd.Parameters.AddWithValue("$maxl", filter.MaxLiveLoadKg.Value);
            }

            if (filter.MinWindPa.HasValue)
            {
                where.Add("wind_pa >= $minw");
                cmd.Parameters.AddWithValue("$minw", filter.MinWindPa.Value);
            }

            if (!string.IsNullOrWhiteSpace(filter.SearchKeyword))
            {
                where.Add("(scheme_label LIKE $kw OR scenario_tag LIKE $kw OR case_label LIKE $kw OR truss_mat LIKE $kw OR plate_mat LIKE $kw OR compliance_verdict LIKE $kw)");
                cmd.Parameters.AddWithValue("$kw", $"%{filter.SearchKeyword.Trim()}%");
            }

            cmd.CommandText = $"""
SELECT * FROM fea_samples
WHERE {string.Join(" AND ", where)}
ORDER BY created_at_utc DESC, id DESC
LIMIT $lim;
""";
            cmd.Parameters.AddWithValue("$lim", Math.Clamp(filter.Limit, 1, 500));
            using var r = cmd.ExecuteReader();
            while (r.Read())
            {
                list.Add(ReadFeaSample(r));
            }
            return list;
        }
    }

    public IReadOnlyList<DesignCaseRecord> QueryDesignCases(int limit = 60)
    {
        lock (_sync)
        {
            var list = new List<DesignCaseRecord>();
            using var conn = OpenConnection();
            using var cmd = conn.CreateCommand();
            cmd.CommandText = """
SELECT id, case_code, title, scene_tags, project_id, release_tag, fea_sample_id,
       is_official_release, gates_passed_count, sw_mass_delta_pct, word_report_path, dwg_binder_path, notes, created_at_utc
FROM design_cases
ORDER BY is_official_release DESC, created_at_utc DESC, id DESC
LIMIT $lim;
""";
            cmd.Parameters.AddWithValue("$lim", Math.Clamp(limit, 1, 300));
            using var r = cmd.ExecuteReader();
            while (r.Read())
            {
                list.Add(new DesignCaseRecord
                {
                    Id = r.GetInt64(0),
                    CaseCode = r.GetString(1),
                    Title = r.GetString(2),
                    SceneTags = r.GetString(3),
                    ProjectId = r.GetString(4),
                    ReleaseTag = r.GetString(5),
                    FeaSampleId = r.IsDBNull(6) ? null : r.GetInt64(6),
                    HasLegacyArchiveFlag = r.GetInt32(7) != 0,
                    GatesPassedCount = r.GetInt32(8),
                    SwMassDeltaPct = r.GetDouble(9),
                    WordReportPath = r.GetString(10),
                    DwgBinderPath = r.GetString(11),
                    Notes = r.GetString(12),
                    CreatedAtUtc = ParseUtc(r.GetString(13))
                });
            }
            return list;
        }
    }

    public EngineeringDbSummary GetSummary()
    {
        lock (_sync)
        {
            using var conn = OpenConnection();
            var summary = new EngineeringDbSummary
            {
                DbFilePath = _dbPath,
                DbFileSizeKb = File.Exists(_dbPath) ? Math.Round(new FileInfo(_dbPath).Length / 1024.0, 1) : 0.0,
                CacheHitCount = _cacheHitCount
            };

            int CountSql(string sql)
            {
                using var c = conn.CreateCommand();
                c.CommandText = sql;
                return Convert.ToInt32(c.ExecuteScalar(), CultureInfo.InvariantCulture);
            }

            summary.TotalSamples = CountSql("SELECT COUNT(*) FROM fea_samples;");
            summary.Pure4DSamples = CountSql($"SELECT COUNT(*) FROM fea_samples WHERE {Pure4DSqlPredicate};");
            summary.LegacyBeamSamples = Math.Max(0, summary.TotalSamples - summary.Pure4DSamples);
            summary.CompliantSamples = CountSql("SELECT COUNT(*) FROM fea_samples WHERE compliance_passed = 1;");
            summary.NonCompliantSamples = summary.TotalSamples - summary.CompliantSamples;
            summary.CalibrationSamples = CountSql("SELECT COUNT(*) FROM fea_samples WHERE source_kind = 'calibration';");
            summary.BackfillSamples = CountSql("SELECT COUNT(*) FROM fea_samples WHERE source_kind = 'ansys_backfill';");
            summary.LiveSamples = CountSql("SELECT COUNT(*) FROM fea_samples WHERE source_kind = 'ansys_live';");
            summary.LhsSamples = CountSql("SELECT COUNT(*) FROM fea_samples WHERE source_kind = 'lhs_doe';");
            summary.FatigueHotspotRows = CountSql("SELECT COUNT(*) FROM fea_fatigue_hotspots;");
            summary.CalibrationLogCount = CountSql("SELECT COUNT(*) FROM surrogate_calibration_logs;");
            summary.CaseCount = CountSql("SELECT COUNT(*) FROM design_cases;");
            summary.LegacyArchiveCaseCount = CountSql("SELECT COUNT(*) FROM design_cases WHERE is_official_release = 1;");
            summary.TrajectoryCount = CountSql("SELECT COUNT(*) FROM optimization_trajectories;");
            summary.RoundCount = CountSql("SELECT COUNT(*) FROM optimization_rounds;");
            summary.CadSyncCount = CountSql("SELECT COUNT(*) FROM cad_sync_audits;");
            summary.MaterialCount = CountSql("SELECT COUNT(*) FROM materials;");
            summary.StandardSectionCount = CountSql("SELECT COUNT(*) FROM standard_sections;");
            summary.CadPartCount = CountSql("SELECT COUNT(*) FROM cad_domain_parts;");

            if (summary.CalibrationLogCount > 0)
            {
                using var errCmd = conn.CreateCommand();
                errCmd.CommandText = summary.Pure4DSamples > 0
                    ? $"""
SELECT AVG(ABS(l.err_mass_pct)), AVG(ABS(l.err_lc2_stress_pct)), AVG(ABS(l.err_lc2_defl_pct)), COUNT(*)
FROM surrogate_calibration_logs l
JOIN fea_samples s ON s.id = l.sample_id
WHERE {Pure4DSqlPredicate.Replace("shell_elems", "s.shell_elems").Replace("modal_f1_hz", "s.modal_f1_hz")};
"""
                    : """
SELECT AVG(ABS(err_mass_pct)), AVG(ABS(err_lc2_stress_pct)), AVG(ABS(err_lc2_defl_pct)), COUNT(*)
FROM surrogate_calibration_logs;
""";
                using var er = errCmd.ExecuteReader();
                if (er.Read())
                {
                    summary.MeanMassErrPct = er.IsDBNull(0) ? 0.0 : Math.Round(er.GetDouble(0), 2);
                    summary.MeanLc2StressErrPct = er.IsDBNull(1) ? 0.0 : Math.Round(er.GetDouble(1), 2);
                    summary.MeanLc2DeflErrPct = er.IsDBNull(2) ? 0.0 : Math.Round(er.GetDouble(2), 2);
                    if (summary.Pure4DSamples > 0 && !er.IsDBNull(3))
                    {
                        summary.CalibrationLogCount = er.GetInt32(3);
                    }
                }
            }

            return summary;
        }
    }

    /// <summary>
    /// Exports 6 UTF-8-BOM research CSV datasets ready for Excel, Origin, or Python matplotlib/seaborn thesis figures.
    /// </summary>
    public ResearchCsvExportResult ExportResearchCsvPack(string outputDirectory)
    {
        outputDirectory = AppPaths.RequireWorkPath(outputDirectory);
        Directory.CreateDirectory(outputDirectory);
        var exportedFiles = new List<string>();
        var totalRows = 0;

        var tables = new (string FileName, string Sql)[]
        {
            ("fea_samples.csv", "SELECT * FROM fea_samples ORDER BY id ASC;"),
            ("surrogate_calibration_logs.csv", "SELECT * FROM surrogate_calibration_logs ORDER BY id ASC;"),
            ("fea_fatigue_hotspots.csv", "SELECT * FROM fea_fatigue_hotspots ORDER BY id ASC;"),
            ("design_cases.csv", "SELECT * FROM design_cases ORDER BY id ASC;"),
            ("optimization_trajectories.csv", "SELECT * FROM optimization_trajectories ORDER BY id ASC;"),
            ("optimization_rounds.csv", "SELECT * FROM optimization_rounds ORDER BY id ASC;")
        };

        lock (_sync)
        {
            using var conn = OpenConnection();
            foreach (var (fileName, sql) in tables)
            {
                var path = Path.Combine(outputDirectory, fileName);
                var rows = ExportQueryToCsv(conn, sql, path);
                exportedFiles.Add(path);
                totalRows += rows;
            }
        }

        return new ResearchCsvExportResult(outputDirectory, exportedFiles, totalRows);
    }

    private static int ExportQueryToCsv(SqliteConnection conn, string sql, string outputPath)
    {
        using var cmd = conn.CreateCommand();
        cmd.CommandText = sql;
        using var reader = cmd.ExecuteReader();
        using var writer = new StreamWriter(outputPath, append: false, new UTF8Encoding(encoderShouldEmitUTF8Identifier: true));

        var cols = reader.FieldCount;
        var headers = new string[cols];
        for (var i = 0; i < cols; i++)
        {
            var name = reader.GetName(i);
            headers[i] = EscapeCsv(name == "is_official_release" ? "legacy_archive_flag" : name);
        }
        writer.WriteLine(string.Join(",", headers) + ",engineering_release");

        var rowCount = 0;
        var values = new string[cols];
        while (reader.Read())
        {
            for (var i = 0; i < cols; i++)
            {
                if (reader.IsDBNull(i))
                {
                    values[i] = string.Empty;
                }
                else
                {
                    var val = reader.GetValue(i);
                    var raw = val is IFormattable fmt
                        ? fmt.ToString(null, CultureInfo.InvariantCulture)
                        : val.ToString() ?? string.Empty;
                    if (raw.Length > 3 && Path.IsPathFullyQualified(raw) && AppPaths.RepositoryRoot is { } repo &&
                        raw.StartsWith(repo + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                        raw = raw[(repo.Length + 1)..];
                    values[i] = EscapeCsv(ResearchScope.NeutralText(raw));
                }
            }
            writer.WriteLine(string.Join(",", values) + ",false");
            rowCount++;
        }

        return rowCount;
    }

    private static string EscapeCsv(string value)
    {
        if (string.IsNullOrEmpty(value)) return string.Empty;
        var clean = value.Replace("\r\n", " ").Replace('\r', ' ').Replace('\n', ' ');
        if (clean.Contains(',') || clean.Contains('"'))
        {
            return "\"" + clean.Replace("\"", "\"\"") + "\"";
        }
        return clean;
    }

    private static void BindSampleParams(SqliteCommand cmd, FeaSampleRecord s)
    {
        cmd.Parameters.AddWithValue("$fp", s.ParamFingerprint);
        cmd.Parameters.AddWithValue("$src", s.SourceKind);
        cmd.Parameters.AddWithValue("$pid", s.ProjectId ?? string.Empty);
        cmd.Parameters.AddWithValue("$clbl", s.CaseLabel ?? string.Empty);
        cmd.Parameters.AddWithValue("$slbl", s.SchemeLabel ?? string.Empty);
        cmd.Parameters.AddWithValue("$stag", s.ScenarioTag ?? string.Empty);
        cmd.Parameters.AddWithValue("$tsha", s.TemplateSha256 ?? string.Empty);
        cmd.Parameters.AddWithValue("$ub", (double)s.UpperB);
        cmd.Parameters.AddWithValue("$uh", (double)s.UpperH);
        cmd.Parameters.AddWithValue("$ut", (double)s.UpperT);
        cmd.Parameters.AddWithValue("$lb", (double)s.LowerB);
        cmd.Parameters.AddWithValue("$lh", (double)s.LowerH);
        cmd.Parameters.AddWithValue("$lt", (double)s.LowerT);
        cmd.Parameters.AddWithValue("$c70", (double)s.Col70T);
        cmd.Parameters.AddWithValue("$wt", (double)s.WebT);
        cmd.Parameters.AddWithValue("$tt", (double)s.TowerT);
        cmd.Parameters.AddWithValue("$pm", (double)s.PlateMidT);
        cmd.Parameters.AddWithValue("$pi", (double)s.PlateIncT);
        cmd.Parameters.AddWithValue("$pk", (double)(s.PlateKickT > 0.1m ? s.PlateKickT : s.PlateIncT));
        cmd.Parameters.AddWithValue("$ptf", (double)s.PortalTf);
        cmd.Parameters.AddWithValue("$ptw", (double)s.PortalTw);
        cmd.Parameters.AddWithValue("$gb", (double)s.GuardrailB);
        cmd.Parameters.AddWithValue("$gt", (double)s.GuardrailT);
        cmd.Parameters.AddWithValue("$ft", (double)s.FlangeT);
        cmd.Parameters.AddWithValue("$tmat", s.TrussMaterialCode);
        cmd.Parameters.AddWithValue("$pmat", s.PortalMaterialCode);
        cmd.Parameters.AddWithValue("$gmat", s.GuardrailMaterialCode);
        cmd.Parameters.AddWithValue("$plmat", s.PlateMaterialCode);
        cmd.Parameters.AddWithValue("$pratio", s.PlateMatRatio);
        cmd.Parameters.AddWithValue("$live", s.RatedLiveLoadKg);
        cmd.Parameters.AddWithValue("$wind", s.WindPressurePa <= 0 ? 125.0 : s.WindPressurePa);
        cmd.Parameters.AddWithValue("$stand", s.StandingLoadN <= 100 ? 3500.0 : s.StandingLoadN);
        cmd.Parameters.AddWithValue("$corr", (int)s.CorrosionLevel);
        cmd.Parameters.AddWithValue("$fcls", s.FatigueWorkClass ?? "E4");
        cmd.Parameters.AddWithValue("$mtot", s.MassTotalKg);
        cmd.Parameters.AddWithValue("$dm", s.DeltaMassKg);
        cmd.Parameters.AddWithValue("$dmpct", s.DeltaMassPct);
        cmd.Parameters.AddWithValue("$mstl", s.MassSteelKg);
        cmd.Parameters.AddWithValue("$mplt", s.MassPlateKg);
        cmd.Parameters.AddWithValue("$mpor", s.MassPortalKg);
        cmd.Parameters.AddWithValue("$mgrd", s.MassGuardrailKg);
        cmd.Parameters.AddWithValue("$mveh", s.MassVehicleKg);
        cmd.Parameters.AddWithValue("$lc1s", s.Lc1StressMpa);
        cmd.Parameters.AddWithValue("$lc1e", s.Lc1EtaPct);
        cmd.Parameters.AddWithValue("$lc1u", s.Lc1DeflectionMm);
        cmd.Parameters.AddWithValue("$lc2s", s.Lc2StressMpa);
        cmd.Parameters.AddWithValue("$lc2e", s.Lc2EtaPct);
        cmd.Parameters.AddWithValue("$lc2u", s.Lc2DeflectionMm);
        cmd.Parameters.AddWithValue("$lc2uz", s.Lc2WindSwayMm);
        cmd.Parameters.AddWithValue("$lc3s", s.Lc3StressMpa);
        cmd.Parameters.AddWithValue("$lc3u", s.Lc3DeflectionMm);
        cmd.Parameters.AddWithValue("$lc4s", s.Lc4StressMpa);
        cmd.Parameters.AddWithValue("$lc4e", s.Lc4EtaPct);
        cmd.Parameters.AddWithValue("$lc4u", s.Lc4DeflectionMm);
        cmd.Parameters.AddWithValue("$lc5u", s.Lc5LiveDeflectionMm);
        cmd.Parameters.AddWithValue("$lc1g1", s.Lc1G1StressMpa);
        cmd.Parameters.AddWithValue("$lc1g2", s.Lc1G2StressMpa);
        cmd.Parameters.AddWithValue("$lc1g2c", s.Lc1G2CStressMpa);
        cmd.Parameters.AddWithValue("$lc1g3", s.Lc1G3StressMpa);
        cmd.Parameters.AddWithValue("$lc1g4", s.Lc1G4StressMpa);
        cmd.Parameters.AddWithValue("$lc2g1", s.Lc2G1StressMpa);
        cmd.Parameters.AddWithValue("$lc2g2", s.Lc2G2StressMpa);
        cmd.Parameters.AddWithValue("$lc2g2c", s.Lc2G2CStressMpa);
        cmd.Parameters.AddWithValue("$lc2g3", s.Lc2G3StressMpa);
        cmd.Parameters.AddWithValue("$lc2g4", s.Lc2G4StressMpa);
        cmd.Parameters.AddWithValue("$ps1", s.PortalStressLc1Mpa);
        cmd.Parameters.AddWithValue("$ps2", s.PortalStressLc2Mpa);
        cmd.Parameters.AddWithValue("$ps4", s.PortalStressLc4Mpa);
        cmd.Parameters.AddWithValue("$she", s.ShellElementCount);
        cmd.Parameters.AddWithValue("$shm", s.ShellMassKg);
        cmd.Parameters.AddWithValue("$sha", s.ShellAllowableMpa);
        cmd.Parameters.AddWithValue("$sh1", s.ShellLc1P35StressMpa);
        cmd.Parameters.AddWithValue("$shp35", s.ShellLc7P35StressMpa);
        cmd.Parameters.AddWithValue("$shp35w", s.ShellLc7P35WrelMm);
        cmd.Parameters.AddWithValue("$shp17", s.ShellLc7P17StressMpa);
        cmd.Parameters.AddWithValue("$shp17w", s.ShellLc7P17WrelMm);
        cmd.Parameters.AddWithValue("$shp11", s.ShellLc7P11StressMpa);
        cmd.Parameters.AddWithValue("$shp18", s.ShellLc7P18StressMpa);
        cmd.Parameters.AddWithValue("$shp16", s.ShellLc7P16StressMpa);
        cmd.Parameters.AddWithValue("$shpass", s.ShellLc7Passed ? 1 : 0);
        cmd.Parameters.AddWithValue("$f1", s.ModalF1Hz);
        cmd.Parameters.AddWithValue("$f2", s.ModalF2Hz);
        cmd.Parameters.AddWithValue("$f3", s.ModalF3Hz);
        cmd.Parameters.AddWithValue("$fk3", s.FatigueMinK3);
        cmd.Parameters.AddWithValue("$fk4", s.FatigueMinK4);
        cmd.Parameters.AddWithValue("$fds", s.FatigueMaxDeltaSigmaMpa);
        cmd.Parameters.AddWithValue("$fdom", s.FatigueControllingDomain ?? string.Empty);
        cmd.Parameters.AddWithValue("$ok1", s.OverturningK1);
        cmd.Parameters.AddWithValue("$ok2", s.OverturningK2);
        cmd.Parameters.AddWithValue("$lrk", s.LightRailReactionKn);
        cmd.Parameters.AddWithValue("$bg2", s.BucklingG2EtaPct);
        cmd.Parameters.AddWithValue("$bg3", s.BucklingG3EtaPct);
        cmd.Parameters.AddWithValue("$safp", s.WholeVehicleSafetyPassed ? 1 : 0);
        cmd.Parameters.AddWithValue("$cost", s.EstimatedVehicleCostRmb);
        cmd.Parameters.AddWithValue("$cpass", s.CompliancePassed ? 1 : 0);
        cmd.Parameters.AddWithValue("$cverd", s.ComplianceVerdict ?? string.Empty);
        cmd.Parameters.AddWithValue("$ems", s.ElapsedMs);
        cmd.Parameters.AddWithValue("$cdir", s.CaseDirectory ?? string.Empty);
        cmd.Parameters.AddWithValue("$cdisp", s.ContourDispPath ?? string.Empty);
        cmd.Parameters.AddWithValue("$cstr", s.ContourStressPath ?? string.Empty);
        cmd.Parameters.AddWithValue("$clc7", s.ContourWalkwayLc7Path ?? string.Empty);
        cmd.Parameters.AddWithValue("$ts", s.CreatedAtUtc.ToString("O"));
    }

    private static FeaSampleRecord ReadFeaSample(SqliteDataReader r)
    {
        double D(string name) => r.GetDouble(r.GetOrdinal(name));
        int I(string name) => r.GetInt32(r.GetOrdinal(name));
        long L(string name) => r.GetInt64(r.GetOrdinal(name));
        string S(string name) => r.IsDBNull(r.GetOrdinal(name)) ? string.Empty : r.GetString(r.GetOrdinal(name));

        return new FeaSampleRecord
        {
            Id = L("id"),
            ParamFingerprint = S("param_fingerprint"),
            SourceKind = S("source_kind"),
            ProjectId = S("project_id"),
            CaseLabel = S("case_label"),
            SchemeLabel = S("scheme_label"),
            ScenarioTag = S("scenario_tag"),
            TemplateSha256 = S("template_sha256"),
            UpperB = (decimal)D("upper_b"),
            UpperH = (decimal)D("upper_h"),
            UpperT = (decimal)D("upper_t"),
            LowerB = (decimal)D("lower_b"),
            LowerH = (decimal)D("lower_h"),
            LowerT = (decimal)D("lower_t"),
            Col70T = (decimal)D("col70_t"),
            WebT = (decimal)D("web_t"),
            TowerT = (decimal)D("tower_t"),
            PlateMidT = (decimal)D("plate_mid_t"),
            PlateIncT = (decimal)D("plate_inc_t"),
            PlateKickT = (decimal)D("plate_kick_t"),
            PortalTf = (decimal)D("portal_tf"),
            PortalTw = (decimal)D("portal_tw"),
            GuardrailB = (decimal)D("guardrail_b"),
            GuardrailT = (decimal)D("guardrail_t"),
            FlangeT = (decimal)D("flange_t"),
            TrussMaterialCode = S("truss_mat"),
            PortalMaterialCode = S("portal_mat"),
            GuardrailMaterialCode = S("guardrail_mat"),
            PlateMaterialCode = S("plate_mat"),
            PlateMatRatio = D("plate_mat_ratio"),
            RatedLiveLoadKg = D("live_load_kg"),
            WindPressurePa = D("wind_pa"),
            StandingLoadN = D("standing_n"),
            CorrosionLevel = (CorrosionEnvironmentLevel)I("corrosion_level"),
            FatigueWorkClass = S("fatigue_class"),
            MassTotalKg = D("mass_total_kg"),
            DeltaMassKg = D("delta_mass_kg"),
            DeltaMassPct = D("delta_mass_pct"),
            MassSteelKg = D("mass_steel_kg"),
            MassPlateKg = D("mass_plate_kg"),
            MassPortalKg = D("mass_portal_kg"),
            MassGuardrailKg = D("mass_guard_kg"),
            MassVehicleKg = D("mass_vehicle_kg"),
            Lc1StressMpa = D("lc1_stress_mpa"),
            Lc1EtaPct = D("lc1_eta_pct"),
            Lc1DeflectionMm = D("lc1_defl_mm"),
            Lc2StressMpa = D("lc2_stress_mpa"),
            Lc2EtaPct = D("lc2_eta_pct"),
            Lc2DeflectionMm = D("lc2_defl_mm"),
            Lc2WindSwayMm = D("lc2_wind_sway_mm"),
            Lc3StressMpa = D("lc3_stress_mpa"),
            Lc3DeflectionMm = D("lc3_defl_mm"),
            Lc4StressMpa = D("lc4_stress_mpa"),
            Lc4EtaPct = D("lc4_eta_pct"),
            Lc4DeflectionMm = D("lc4_defl_mm"),
            Lc5LiveDeflectionMm = D("lc5_live_defl_mm"),
            Lc1G1StressMpa = D("lc1_g1_mpa"),
            Lc1G2StressMpa = D("lc1_g2_mpa"),
            Lc1G2CStressMpa = D("lc1_g2c_mpa"),
            Lc1G3StressMpa = D("lc1_g3_mpa"),
            Lc1G4StressMpa = D("lc1_g4_mpa"),
            Lc2G1StressMpa = D("lc2_g1_mpa"),
            Lc2G2StressMpa = D("lc2_g2_mpa"),
            Lc2G2CStressMpa = D("lc2_g2c_mpa"),
            Lc2G3StressMpa = D("lc2_g3_mpa"),
            Lc2G4StressMpa = D("lc2_g4_mpa"),
            PortalStressLc1Mpa = D("portal_lc1_mpa"),
            PortalStressLc2Mpa = D("portal_lc2_mpa"),
            PortalStressLc4Mpa = D("portal_lc4_mpa"),
            ShellElementCount = I("shell_elems"),
            ShellMassKg = D("shell_mass_kg"),
            ShellAllowableMpa = D("shell_allow_mpa"),
            ShellLc1P35StressMpa = D("shell_lc1_p35_mpa"),
            ShellLc7P35StressMpa = D("shell_lc7_p35_mpa"),
            ShellLc7P35WrelMm = D("shell_lc7_p35_wrel_mm"),
            ShellLc7P17StressMpa = D("shell_lc7_p17_mpa"),
            ShellLc7P17WrelMm = D("shell_lc7_p17_wrel_mm"),
            ShellLc7P11StressMpa = D("shell_lc7_p11_mpa"),
            ShellLc7P18StressMpa = D("shell_lc7_p18_mpa"),
            ShellLc7P16StressMpa = D("shell_lc7_p16_mpa"),
            ShellLc7Passed = I("shell_lc7_passed") != 0,
            ModalF1Hz = D("modal_f1_hz"),
            ModalF2Hz = D("modal_f2_hz"),
            ModalF3Hz = D("modal_f3_hz"),
            FatigueMinK3 = D("fatigue_k3"),
            FatigueMinK4 = D("fatigue_k4"),
            FatigueMaxDeltaSigmaMpa = D("fatigue_delta_s_mpa"),
            FatigueControllingDomain = S("fatigue_domain"),
            OverturningK1 = D("overturning_k1"),
            OverturningK2 = D("overturning_k2"),
            LightRailReactionKn = D("light_rail_kn"),
            BucklingG2EtaPct = D("buck_g2_eta_pct"),
            BucklingG3EtaPct = D("buck_g3_eta_pct"),
            WholeVehicleSafetyPassed = I("safety_passed") != 0,
            EstimatedVehicleCostRmb = D("cost_rmb"),
            CompliancePassed = I("compliance_passed") != 0,
            ComplianceVerdict = S("compliance_verdict"),
            ElapsedMs = L("elapsed_ms"),
            CaseDirectory = S("case_dir"),
            ContourDispPath = S("contour_disp_path"),
            ContourStressPath = S("contour_stress_path"),
            ContourWalkwayLc7Path = S("contour_lc7_path"),
            CreatedAtUtc = ParseUtc(S("created_at_utc"))
        };
    }

    private static DateTime ParseUtc(string raw) =>
        DateTime.TryParse(raw, CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind, out var dt)
            ? dt
            : DateTime.UtcNow;
}
