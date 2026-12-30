#include "harness_runner.h"
#include "native_input.h"
#include "if4_case_binding.h"

#include <fcntl.h>
#include <algorithm>
#include <cerrno>
#include <charconv>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <locale>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <sys/resource.h>
#include <unistd.h>
#include <vector>
#include <openssl/sha.h>

#include "rapidflow_apx/authoritative_graph.h"
#include "rapidflow_apx/engine_counters.h"
#include "rapidflow_apx/json_mini.h"
#include "rapidflow_apx/profiler.h"
#include "rapidflow_apx/query_plan.h"
#include "rapidflow_apx/tuple_sink.h"
#include "rapidflow_apx/typed_codec.h"

namespace rapidflow_apx {

struct NativeDmBAccess {
    static auto initialize_fcm(ApxStreamingEngine& engine, uint64_t work_limit) {
        return engine.initialize_fcm(work_limit);
    }
    static auto initialize_frontier(ApxStreamingEngine& engine) { return engine.initialize_static_frontier(); }
    static auto initialize_order_c_memo(ApxStreamingEngine& engine, const HarnessOptions& opts) {
        return engine.initialize_order_c_memo(opts.order_c_bytes, opts.order_c_init_touches);
    }
    static auto initialize_order_c(ApxStreamingEngine& engine, const HarnessOptions& opts) {
        return engine.initialize_order_c(opts.order_c_bytes, opts.order_c_init_touches, opts.order_c_step_limit);
    }
    static auto initialize(ApxStreamingEngine& engine) { return engine.initialize_dm_b(); }
};

namespace {
struct DmBInitIntegrityFailure {};
struct FrontierInitIntegrityFailure {};
struct OrderCInitIntegrityFailure {};
struct FcmInitIntegrityFailure {};
}


const char* execution_purpose_name(ExecutionPurpose purpose) noexcept {
    switch (purpose) {
        case ExecutionPurpose::CORRECTNESS: return "correctness";
        case ExecutionPurpose::PERFORMANCE: return "performance";
        case ExecutionPurpose::DIAGNOSTIC: return "diagnostic";
    }
    return "correctness";
}

bool parse_execution_purpose(const std::string& text, ExecutionPurpose& purpose) noexcept {
    if (text == "correctness") {
        purpose = ExecutionPurpose::CORRECTNESS;
        return true;
    }
    if (text == "performance") {
        purpose = ExecutionPurpose::PERFORMANCE;
        return true;
    }
    if (text == "diagnostic") {
        purpose = ExecutionPurpose::DIAGNOSTIC;
        return true;
    }
    return false;
}

const char* ordering_policy_name(OrderingPolicy policy) noexcept {
    switch (policy) {
        case OrderingPolicy::INPUT: return "input";
        case OrderingPolicy::CANONICAL: return "canonical";
    }
    return "input";
}

bool parse_ordering_policy(const std::string& text, OrderingPolicy& policy) noexcept {
    if (text == "input") {
        policy = OrderingPolicy::INPUT;
        return true;
    }
    if (text == "canonical") {
        policy = OrderingPolicy::CANONICAL;
        return true;
    }
    return false;
}

namespace {

inline void notify_observer(
    BoundaryObserverFn observer,
    MeasurementStage stage,
    uint64_t step_idx,
    void* ctx
) {
    if (observer) {
        observer(stage, step_idx, ctx);
    }
}

std::string compute_sha256_hex(const std::string& data) {
    unsigned char hash[SHA256_DIGEST_LENGTH];
    SHA256(reinterpret_cast<const unsigned char*>(data.data()), data.size(), hash);
    std::ostringstream oss;
    for (int i = 0; i < SHA256_DIGEST_LENGTH; ++i) {
        oss << std::hex << std::setw(2) << std::setfill('0') << static_cast<int>(hash[i]);
    }
    return oss.str();
}

bool write_json_file_safe(const std::string& path, const std::string& content, std::string& err_msg) {
    std::ofstream out(path, std::ios::out | std::ios::trunc);
    if (!out.is_open()) {
        err_msg = "Cannot open output file: " + path;
        return false;
    }
    out << content << "\n";
    out.flush();
    if (!out.good() || out.fail() || out.bad()) {
        err_msg = "Stream write or flush error on: " + path;
        return false;
    }
    out.close();
    if (out.fail()) {
        err_msg = "Stream close error on: " + path;
        return false;
    }
    return true;
}

void append_tuple_list_json(std::string& out, const std::vector<std::vector<int64_t>>& tuples) {
    out.push_back('[');
    char num_buf[32];
    for (size_t i = 0; i < tuples.size(); ++i) {
        if (i > 0) out.push_back(',');
        out.push_back('[');
        const auto& tup = tuples[i];
        for (size_t j = 0; j < tup.size(); ++j) {
            if (j > 0) out.push_back(',');
            auto res = std::to_chars(num_buf, num_buf + sizeof(num_buf), tup[j]);
            out.append(num_buf, static_cast<size_t>(res.ptr - num_buf));
        }
        out.push_back(']');
    }
    out.push_back(']');
}

std::string serialize_step_json_with_tuples(
    json::Value step_meta,
    const std::vector<std::vector<int64_t>>& entered,
    const std::vector<std::vector<int64_t>>& exited
) {
    step_meta.obj.erase("entered_tuples");
    step_meta.obj.erase("exited_tuples");
    std::string meta_str = json::serialize(step_meta, 0);
    // Strip trailing '}' (or whitespace before '}') so tuples are injected inline cleanly
    size_t close_pos = meta_str.rfind('}');
    if (close_pos == std::string::npos) {
        throw std::logic_error("Expected JSON object serialization ending with '}'");
    }
    bool empty_obj = true;
    for (size_t k = 1; k < close_pos; ++k) {
        if (!std::isspace(static_cast<unsigned char>(meta_str[k]))) {
            empty_obj = false;
            break;
        }
    }
    meta_str.resize(close_pos);
    meta_str.reserve(meta_str.size() + 48 + (entered.size() + exited.size()) * 16);
    if (!empty_obj) meta_str.push_back(',');
    meta_str.append("\"entered_tuples\":");
    append_tuple_list_json(meta_str, entered);
    meta_str.append(",\"exited_tuples\":");
    append_tuple_list_json(meta_str, exited);
    meta_str.push_back('}');
    return meta_str;
}

// Exclusive creation prevents Graph reports from modifying an input inode,
// including when another process changes a pathname during ingestion.
class NativeReportFile {
public:
    ~NativeReportFile() {
        if (fd_ >= 0) ::close(fd_);
    }

    std::string create(const std::string& path) {
        fd_ = ::open(path.c_str(), O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0666);
        if (fd_ < 0) throw NativeIoException("Cannot create new report '" + path + "': " + std::strerror(errno));
        return "/proc/self/fd/" + std::to_string(fd_);
    }

private:
    int fd_{-1};
};

bool write_root_with_steps_streamed(
    const std::string& path,
    json::Value& root_out,
    std::vector<std::string>& serialized_steps,
    std::string& err_msg
) {
    root_out.obj.erase("steps");
    std::string root_str = json::serialize(root_out, 0);
    size_t close_pos = root_str.rfind('}');
    if (close_pos == std::string::npos) {
        err_msg = "Malformed root JSON object during serialization";
        return false;
    }
    bool empty_obj = true;
    for (size_t k = 1; k < close_pos; ++k) {
        if (!std::isspace(static_cast<unsigned char>(root_str[k]))) {
            empty_obj = false;
            break;
        }
    }
    root_str.resize(close_pos);

    std::ofstream out(path, std::ios::out | std::ios::trunc);
    if (!out.is_open()) {
        err_msg = "Cannot open output file: " + path;
        return false;
    }
    out.write(root_str.data(), static_cast<std::streamsize>(root_str.size()));
    std::string().swap(root_str);
    if (!empty_obj) out.put(',');
    out.write("\"steps\":[", 9);
    for (size_t i = 0; i < serialized_steps.size(); ++i) {
        if (i > 0) out.put(',');
        out.write(serialized_steps[i].data(), static_cast<std::streamsize>(serialized_steps[i].size()));
        std::string().swap(serialized_steps[i]);
    }
    out.write("]}\n", 3);
    out.flush();
    if (!out.good() || out.fail() || out.bad()) {
        err_msg = "Stream write or flush error on: " + path;
        return false;
    }
    out.close();
    if (out.fail()) {
        err_msg = "Stream close error on: " + path;
        return false;
    }
    return true;
}

const char* canonical_update_op(const std::string& op) noexcept {
    if (op == "+" || op == "INSERT" || op == "INS") return "+";
    if (op == "-" || op == "DELETE" || op == "DEL") return "-";
    return nullptr;
}

json::Value make_step_record(size_t index, const char* status) {
    json::Value record = json::Value::make_object();
    record["step_index"] = json::Value(static_cast<int64_t>(index));
    record["status"] = json::Value(status);
    record["commit_status"] = json::Value("NOT_COMMITTED");
    record["error"] = json::Value("");
    record["error_category"] = json::Value("NONE");
    record["entered_tuples"] = json::Value::make_array();
    record["exited_tuples"] = json::Value::make_array();
    return record;
}

json::Value unattempted_update(size_t index, const json::Value& update) {
    auto record = make_step_record(index, "UNATTEMPTED");
    if (!update.is_object()) return record;
    if (update.contains("op") && update["op"].is_string()) {
        if (const char* op = canonical_update_op(update["op"].as_string())) {
            record["op"] = json::Value(op);
        }
    }
    for (const char* endpoint : {"u", "v"}) {
        if (update.contains(endpoint) && update[endpoint].is_int()) {
            record[endpoint] = update[endpoint];
        }
    }
    if (update.contains("label") && (update["label"].is_int() || update["label"].is_string())) {
        record["label"] = update["label"];
    }
    return record;
}

json::Value unattempted_common_update(size_t index, const CommonUpdateRecord& rec) {
    auto record = make_step_record(index, "UNATTEMPTED");
    record["op"] = json::Value(rec.op == UpdateOp::INSERT ? "+" : "-");
    record["u"] = json::Value(rec.ext_u);
    record["v"] = json::Value(rec.ext_v);
    record["label"] = rec.label.type == LabelType::INT64 ? json::Value(rec.label.int_val) : json::Value(rec.label.str_val);
    return record;
}

void attach_native_provenance(json::Value& root_out, const InputProvenance& prov, OrderingPolicy pol) {
    root_out["input_format"] = json::Value(prov.input_format);
    root_out["ordering_policy"] = json::Value(ordering_policy_name(pol));
    json::Value p = json::Value::make_object();
    p["data_graph_sha256"] = json::Value(prov.data_graph_sha256);
    p["query_graph_sha256"] = json::Value(prov.query_graph_sha256);
    p["stream_sha256"] = json::Value(prov.stream_sha256);
    p["archival_layout_verified"] = json::Value(prov.archival_layout_verified);
    p["numeric_preserved"] = json::Value(prov.numeric_preserved);
    if (prov.has_codec) {
        p["codec_sha256"] = json::Value(prov.codec_sha256);
        p["codec_schema"] = json::Value(prov.codec_schema);
    }
    if (prov.has_manifest) {
        p["manifest_sha256"] = json::Value(prov.manifest_sha256);
        p["manifest_schema"] = json::Value(prov.manifest_schema);
        p["storage_mode"] = json::Value(prov.storage_mode);
        p["dataset_id"] = json::Value(prov.dataset_id);
        p["peak_edges_checked"] = json::Value(prov.peak_edges_checked);
    }
    root_out["input_provenance"] = std::move(p);
}

struct StepFailure {
    const char* category;
    ExitCode exit_code;
    const char* resource_reason = nullptr;
};

StepFailure pre_execution_failure(const std::exception& error) noexcept {
    if (dynamic_cast<const NativeResourceLimitException*>(&error)) {
        return {"RESOURCE_LIMIT_ERROR", ExitCode::RESOURCE_LIMIT_ERROR, "CONFIGURED_RESOURCE_LIMIT"};
    }
    if (dynamic_cast<const std::bad_alloc*>(&error)) {
        return {"RESOURCE_LIMIT_ERROR", ExitCode::RESOURCE_LIMIT_ERROR, "ALLOCATION_FAILURE"};
    }
    return {"INPUT_SCHEMA_ERROR", ExitCode::INPUT_PARSE_ERROR};
}

StepFailure step_failure(StepStatus status, const std::string& error) noexcept {
    if (status == StepStatus::PREVALIDATION_FAILED) return {"PREVALIDATION_ERROR", ExitCode::STEP_FAILURE};
    if (status == StepStatus::FAULT_INJECTED) return {"FAULT_INJECTED", ExitCode::STEP_FAILURE};
    if (status == StepStatus::INVARIANT_VIOLATION) return {"INVARIANT_VIOLATION", ExitCode::STEP_FAILURE};
    if (status == StepStatus::RESOURCE_EXHAUSTED) {
        return {"RESOURCE_LIMIT_ERROR", ExitCode::RESOURCE_LIMIT_ERROR, "ALLOCATION_FAILURE"};
    }
    if (status == StepStatus::CALLBACK_ABORTED && error.find("Work budget exceeded") != std::string::npos) {
        return {"WORK_BUDGET_EXCEEDED", ExitCode::WORK_BUDGET_EXCEEDED};
    }
    return {"STEP_FAILURE", ExitCode::STEP_FAILURE};
}

TypedLabel parse_typed_label(const json::Value& v) {
    if (v.is_int()) {
        return TypedLabel::from_int(v.as_int());
    }
    if (v.is_string()) {
        return TypedLabel::from_string(v.as_string());
    }
    throw std::invalid_argument("Invalid label type in JSON: must be int or string (boolean, float, null, etc. are rejected)");
}

json::Value typed_label_to_json(const TypedLabel& lbl) {
    if (lbl.type == LabelType::INT64) {
        return json::Value(lbl.int_val);
    }
    return json::Value(lbl.str_val);
}

constexpr uint64_t CANONICAL_MAX_WORK_CAP = 500000;
constexpr uint64_t MIB = 1024 * 1024;
constexpr uint64_t BOUNDED_MEMORY_BYTES = 512 * MIB;
constexpr unsigned int BOUNDED_TIMEOUT_SECONDS = 30;

using ResourceLimit = std::optional<uint64_t>;

struct ResolvedResources {
    bool full{false};
    ResourceLimit memory_bytes;
    ResourceLimit timeout_seconds;
    ResourceLimit cli_work;
    ResourceLimit workload_work;
    ResourceLimit effective_work;
    bool workload_constraint_known{false};
    rlimit inherited_memory{};
    rlim_t effective_memory{RLIM_INFINITY};

    void resolve_work(ResourceLimit workload) noexcept {
        workload_work = workload;
        effective_work = full ? cli_work : ResourceLimit{CANONICAL_MAX_WORK_CAP};
        if (!full && cli_work) effective_work = std::min(*effective_work, *cli_work);
        if (workload && (!effective_work || *workload < *effective_work)) {
            effective_work = workload;
        }
    }
};

ResolvedResources resolve_resources(const HarnessOptions& opts) {
    ResolvedResources resources;
    resources.full = opts.resource_policy == ResourcePolicy::FULL;
    if (!resources.full) {
        if (opts.memory_limit_set || (opts.wall_timeout_set && !opts.wall_timeout_seconds)
            || opts.cli_work_unlimited) {
            throw NativeCliConflictException("Memory options, timeout none and unlimited work require --resource-policy full");
        }
        resources.memory_bytes = BOUNDED_MEMORY_BYTES;
        resources.timeout_seconds = opts.wall_timeout_seconds.value_or(BOUNDED_TIMEOUT_SECONDS);
        if (*resources.timeout_seconds == 0 || *resources.timeout_seconds > 60) {
            throw NativeCliConflictException("--wall-timeout-seconds must be in range 1..60");
        }
    } else {
        if (opts.memory_limit_mib) {
            const auto max_rlim = std::min<uint64_t>(std::numeric_limits<rlim_t>::max(), RLIM_INFINITY - 1);
            if (*opts.memory_limit_mib == 0 || *opts.memory_limit_mib > max_rlim / MIB) {
                throw NativeCliConflictException("--memory-limit-mib exceeds the representable finite address-space range");
            }
            resources.memory_bytes = *opts.memory_limit_mib * MIB;
        }
        resources.timeout_seconds = opts.wall_timeout_seconds;
        if (resources.timeout_seconds && (*resources.timeout_seconds == 0 ||
            *resources.timeout_seconds > std::numeric_limits<unsigned int>::max())) {
            throw NativeCliConflictException("--wall-timeout-seconds exceeds the representable alarm range");
        }
    }
    if (opts.cli_max_work_set) resources.cli_work = opts.cli_max_work;
    resources.resolve_work(std::nullopt);
    return resources;
}

void apply_process_caps(ResolvedResources& resources, bool apply_limits) {
    if (resources.full) {
        if (getrlimit(RLIMIT_AS, &resources.inherited_memory) != 0) {
            throw std::runtime_error("Failed to read RLIMIT_AS: " + std::string(strerror(errno)));
        }
        resources.effective_memory = resources.inherited_memory.rlim_cur;
    }
    if (!apply_limits) {
        resources.timeout_seconds.reset();
        return;
    }
    if (resources.memory_bytes) {
        const auto requested = static_cast<rlim_t>(*resources.memory_bytes);
        const rlimit target = resources.full
            ? rlimit{std::min(resources.inherited_memory.rlim_cur, requested), resources.inherited_memory.rlim_max}
            : rlimit{requested, requested};
        if ((!resources.full || target.rlim_cur < resources.inherited_memory.rlim_cur)
            && setrlimit(RLIMIT_AS, &target) != 0) {
            throw std::runtime_error("Failed to set RLIMIT_AS address space limit: " + std::string(strerror(errno)));
        }
        resources.effective_memory = target.rlim_cur;
    }
    if (resources.timeout_seconds) alarm(static_cast<unsigned int>(*resources.timeout_seconds));
}

json::Value unsigned_json(uint64_t value) {
    if (value > static_cast<uint64_t>(std::numeric_limits<int64_t>::max())) {
        return json::Value(std::to_string(value));
    }
    return json::Value(static_cast<int64_t>(value));
}

json::Value counter_json(DiagnosticCounter value) {
    return value.overflowed() ? json::Value("overflow") : unsigned_json(value);
}

json::Value limit_json(ResourceLimit limit, const char* disabled) {
    return limit ? unsigned_json(*limit) : json::Value(disabled);
}

json::Value requested_limit_json(ResourceLimit limit, bool explicitly_disabled, const char* disabled) {
    return explicitly_disabled ? limit_json(limit, disabled) : (limit ? unsigned_json(*limit) : json::Value());
}

json::Value report_work_budget(const ResolvedResources& resources, const HarnessOptions& opts) {
    json::Value work = json::Value::make_object();
    if (!resources.full) {
        work["default_limit"] = unsigned_json(CANONICAL_MAX_WORK_CAP);
        work["canonical_cap"] = unsigned_json(CANONICAL_MAX_WORK_CAP);
        work["workload_requested_limit"] = unsigned_json(resources.workload_work.value_or(CANONICAL_MAX_WORK_CAP));
        work["cli_requested_limit"] = unsigned_json(resources.cli_work.value_or(CANONICAL_MAX_WORK_CAP));
    } else {
        work["default_limit"] = json::Value("unlimited");
        work["canonical_cap"] = json::Value("unlimited");
        work["workload_requested_limit"] = requested_limit_json(resources.workload_work, false, "unlimited");
        work["workload_constraint_known"] = json::Value(resources.workload_constraint_known);
        work["cli_requested_limit"] = requested_limit_json(resources.cli_work, opts.cli_work_unlimited, "unlimited");
    }
    work["effective_limit"] = resources.full && !resources.workload_constraint_known
        ? json::Value() : limit_json(resources.effective_work, "unlimited");
    return work;
}

json::Value report_full_resources(const ResolvedResources& resources, const HarnessOptions& opts, bool legacy_json) {
    const auto rlim_json = [](rlim_t value) {
        return value == RLIM_INFINITY ? json::Value("unlimited") : unsigned_json(value);
    };
    json::Value detail = json::Value::make_object();
    detail["name"] = json::Value("full");
    detail["requested_memory_limit_mib"] = requested_limit_json(opts.memory_limit_mib, opts.memory_limit_set, "unlimited");
    detail["inherited_address_space_soft_limit_bytes"] = rlim_json(resources.inherited_memory.rlim_cur);
    detail["inherited_address_space_hard_limit_bytes"] = rlim_json(resources.inherited_memory.rlim_max);
    detail["effective_address_space_limit_bytes"] = rlim_json(resources.effective_memory);
    detail["requested_wall_timeout_seconds"] = requested_limit_json(opts.wall_timeout_seconds, opts.wall_timeout_set, "none");
    detail["effective_wall_timeout_seconds"] = limit_json(resources.timeout_seconds, "none");
    if (!legacy_json) {
        const auto& limits = opts.resource_limits;
        json::Value admission = json::Value::make_object();
        admission["max_input_bytes"] = unsigned_json(limits.max_input_bytes);
        admission["max_line_bytes"] = unsigned_json(limits.max_line_bytes);
        admission["max_metadata_bytes"] = unsigned_json(limits.max_metadata_bytes);
        admission["max_vertices"] = unsigned_json(limits.max_vertices);
        admission["max_edges"] = unsigned_json(limits.max_edges);
        admission["max_query_vertices"] = unsigned_json(limits.max_query_vertices);
        admission["max_updates"] = unsigned_json(limits.max_updates);
        detail["native_input_admission"] = std::move(admission);
    }
    return detail;
}

json::Value build_graph_state_json(const ApxAuthoritativeGraph& graph, const ApxTypedCodec& codec) {
    json::Value g_state = json::Value::make_object();
    g_state["vertices_count"] = json::Value(graph.get_vertices_count());
    g_state["edges_count"] = json::Value(graph.get_edges_count());

    uint32_t num_dverts = codec.data_vertices_count();
    struct VertDiag {
        int64_t id;
        TypedLabel label;
        uint32_t degree;
        std::vector<int64_t> neighbors;
    };
    std::vector<VertDiag> sorted_verts;
    for (uint32_t du = 0; du < num_dverts; ++du) {
        if (graph.has_vertex(du)) {
            int64_t ext_id = codec.decode_data_vertex(du);
            TypedLabel vlbl = codec.decode_vertex_label(graph.get_vertex_label(du));
            uint32_t deg = graph.get_degree(du);
            std::vector<uint32_t> d_nbrs = graph.get_neighbors(du);
            std::vector<int64_t> ext_nbrs;
            ext_nbrs.reserve(d_nbrs.size());
            for (uint32_t dn : d_nbrs) {
                ext_nbrs.push_back(codec.decode_data_vertex(dn));
            }
            std::sort(ext_nbrs.begin(), ext_nbrs.end());
            sorted_verts.push_back({ext_id, vlbl, deg, std::move(ext_nbrs)});
        }
    }
    std::sort(sorted_verts.begin(), sorted_verts.end(), [](const VertDiag& a, const VertDiag& b) {
        return a.id < b.id;
    });

    json::Value v_arr = json::Value::make_array();
    json::Value nbr_obj = json::Value::make_object();
    for (const auto& vd : sorted_verts) {
        json::Value v_item = json::Value::make_object();
        v_item["id"] = json::Value(vd.id);
        v_item["label"] = typed_label_to_json(vd.label);
        v_item["degree"] = json::Value(vd.degree);
        v_arr.push_back(v_item);

        json::Value n_list = json::Value::make_array();
        for (int64_t nid : vd.neighbors) {
            n_list.push_back(json::Value(nid));
        }
        nbr_obj[std::to_string(vd.id)] = n_list;
    }
    g_state["vertices"] = v_arr;
    g_state["neighbors"] = nbr_obj;

    struct EdgeDiag {
        int64_t u;
        int64_t v;
        TypedLabel label;
    };
    std::vector<EdgeDiag> sorted_edges;
    for (uint32_t du = 0; du < num_dverts; ++du) {
        if (!graph.has_vertex(du)) continue;
        int64_t ext_u_node = codec.decode_data_vertex(du);
        for (uint32_t dv : graph.get_neighbors(du)) {
            if (du < dv) {
                int64_t ext_v_node = codec.decode_data_vertex(dv);
                auto el = graph.get_edge_label(du, dv);
                if (el.exists) {
                    TypedLabel elbl = codec.decode_edge_label(el.label);
                    int64_t mn = std::min(ext_u_node, ext_v_node);
                    int64_t mx = std::max(ext_u_node, ext_v_node);
                    sorted_edges.push_back({mn, mx, elbl});
                }
            }
        }
    }
    std::sort(sorted_edges.begin(), sorted_edges.end(), [](const EdgeDiag& a, const EdgeDiag& b) {
        if (a.u != b.u) return a.u < b.u;
        return a.v < b.v;
    });

    json::Value e_arr = json::Value::make_array();
    for (const auto& ed : sorted_edges) {
        json::Value e_item = json::Value::make_object();
        e_item["u"] = json::Value(ed.u);
        e_item["v"] = json::Value(ed.v);
        e_item["label"] = typed_label_to_json(ed.label);
        e_arr.push_back(e_item);
    }
    g_state["edges"] = e_arr;
    return g_state;
}

const char* nlf_mode_name(NlfMode mode) {
    switch (mode) {
        case NlfMode::NONE: return "none";
        case NlfMode::STATIC: return "static";
        case NlfMode::RESIDUAL: return "residual";
    }
    throw std::logic_error("Unknown native NLF mode");
}

const char* neighbor_mode_name(NeighborMode mode) noexcept {
    switch (mode) {
        case NeighborMode::BUFFER: return "buffer";
        case NeighborMode::MERGE: return "merge";
        case NeighborMode::LEGACY:
        default: return "legacy";
    }
}

void add_neighbor_counters(json::Value& out, const EngineCounters& counters) {
    out["neighbor_buffer_retrieval_calls"] = counter_json(counters.neighbor_buffer_retrieval_calls);
    out["neighbor_buffer_growth_calls"] = counter_json(counters.neighbor_buffer_growth_calls);
    out["neighbor_buffer_no_growth_calls"] = counter_json(counters.neighbor_buffer_no_growth_calls);
    out["neighbor_merge_retrieval_calls"] = counter_json(counters.neighbor_merge_retrieval_calls);
    out["neighbor_merge_linear_calls"] = counter_json(counters.neighbor_merge_linear_calls);
    out["neighbor_merge_fast_path_calls"] = counter_json(counters.neighbor_merge_fast_path_calls);
    out["neighbor_merge_fallback_calls"] = counter_json(counters.neighbor_merge_fallback_calls);
}

void add_residual_counters(json::Value& out, const EngineCounters& counters) {
    out["nlf_residual_checks"] = counter_json(counters.nlf_residual_checks);
    out["nlf_residual_pruned"] = counter_json(counters.nlf_residual_pruned);
    out["nlf_residual_anchor_checks"] = counter_json(counters.nlf_residual_anchor_checks);
    out["nlf_residual_anchor_pruned"] = counter_json(counters.nlf_residual_anchor_pruned);
    out["nlf_residual_signature_lookups"] = counter_json(counters.nlf_residual_signature_lookups);
    out["nlf_residual_missing_commits"] = counter_json(counters.nlf_residual_missing_commits);
    out["nlf_residual_missing_undos"] = counter_json(counters.nlf_residual_missing_undos);
}

void populate_counters_json(json::Value& cnt_json, const EngineCounters& c, EngineType engine_type) {
    cnt_json["work_units"] = counter_json(c.work_units);
    cnt_json["max_work"] = limit_json(c.max_work, "unlimited");
    cnt_json["dfs_states"] = counter_json(c.dfs_states);
    cnt_json["candidate_evaluations"] = counter_json(c.candidate_evaluations);
    cnt_json["candidate_extensions"] = counter_json(c.candidate_extensions);
    cnt_json["edge_lookups"] = counter_json(c.edge_lookups);
    cnt_json["vertex_label_checks"] = counter_json(c.vertex_label_checks);
    cnt_json["anchors_started"] = counter_json(c.anchors_started);
    cnt_json["raw_emissions"] = counter_json(c.raw_emissions);
    cnt_json["unique_emissions"] = counter_json(c.unique_emissions);
    cnt_json["committed_emissions"] = counter_json(c.committed_emissions);
    cnt_json["discarded_emissions"] = counter_json(c.discarded_emissions);
    if (engine_type == EngineType::M1) {
        cnt_json["variants_started"] = counter_json(c.variants_started);
        cnt_json["raw_exact_results"] = counter_json(c.raw_exact_results);
        cnt_json["missing_set_rejections"] = counter_json(c.missing_set_rejections);
    } else {
        cnt_json["edge_decisions"] = counter_json(c.edge_decisions);
        cnt_json["missing_branches"] = counter_json(c.missing_branches);
        cnt_json["commitment_checks"] = counter_json(c.commitment_checks);
        cnt_json["commitment_rejections"] = counter_json(c.commitment_rejections);
    }
    add_neighbor_counters(cnt_json, c);
    add_residual_counters(cnt_json, c);
    cnt_json["nlf_static_checks"] = counter_json(c.nlf_static_checks);
    cnt_json["nlf_static_pruned"] = counter_json(c.nlf_static_pruned);
    cnt_json["nlf_signature_lookups"] = counter_json(c.nlf_signature_lookups);
    cnt_json["nlf_anchor_checks"] = counter_json(c.nlf_anchor_checks);
    cnt_json["nlf_anchor_pruned"] = counter_json(c.nlf_anchor_pruned);
    cnt_json["nlf_index_cell_updates"] = counter_json(c.nlf_index_cell_updates);
    cnt_json["nlf_index_rollback_cells"] = counter_json(c.nlf_index_rollback_cells);
    cnt_json["nlf_index_initialization_cells"] = counter_json(c.nlf_index_initialization_cells);
}

struct RetainedStepOutcome {
    size_t step_index{0};
    bool has_op{false};
    const char* canonical_op{nullptr};
    int64_t ext_u{0};
    int64_t ext_v{0};
    bool has_label{false};
    TypedLabel label{};
    bool pre_exec_error{false};
    StepFailure pre_exec_failure{"NONE", ExitCode::SUCCESS};
    std::string pre_exec_message{};
    bool has_step_res{false};
    StreamStepResult step_res{};
    std::string fault_tag{};
};

int64_t read_self_vmhwm_kib() noexcept {
    std::ifstream ifs("/proc/self/status");
    if (!ifs.is_open()) return -1;
    std::string line;
    while (std::getline(ifs, line)) {
        if (line.compare(0, 6, "VmHWM:") == 0) {
            const char* p = line.c_str() + 6;
            while (*p == ' ' || *p == '\t') ++p;
            char* endp = nullptr;
            long long val = std::strtoll(p, &endp, 10);
            if (endp != p && val > 0) {
                return static_cast<int64_t>(val);
            }
            return -1;
        }
    }
    return -1;
}

void attach_measurement_metadata(
    json::Value& root_out,
    ExecutionPurpose purpose,
    bool profiling_enabled,
    bool deep_diagnostics_enabled,
    const MacroTiming& macro_timing
) {
    root_out["measurement_schema_version"] = json::Value(1);
    root_out["execution_purpose"] = json::Value(execution_purpose_name(purpose));
    root_out["profiling_enabled"] = json::Value(profiling_enabled);
    root_out["deep_diagnostics_enabled"] = json::Value(deep_diagnostics_enabled);
    json::Value mt = json::Value::make_object();
    mt["clock_source"] = json::Value("std::chrono::steady_clock");
    mt["input_parsing_ns"] = json::Value(static_cast<int64_t>(macro_timing.input_parsing_ns));
    mt["initialization_wall_ns"] = json::Value(static_cast<int64_t>(macro_timing.initialization_wall_ns));
    mt["graph_init_ns"] = json::Value(static_cast<int64_t>(macro_timing.graph_init_ns));
    mt["query_prep_ns"] = json::Value(static_cast<int64_t>(macro_timing.query_prep_ns));
    mt["engine_and_nlf_init_ns"] = json::Value(static_cast<int64_t>(macro_timing.engine_and_nlf_init_ns));
    mt["streaming_loop_wall_ns"] = json::Value(static_cast<int64_t>(macro_timing.streaming_loop_wall_ns));
    mt["reporting_wall_ns"] = json::Value(static_cast<int64_t>(macro_timing.reporting_wall_ns));
    const int64_t vmhwm_kib = read_self_vmhwm_kib();
    if (vmhwm_kib > 0) {
        mt["child_vm_hwm_kib"] = json::Value(vmhwm_kib);
        mt["child_vm_hwm_bytes"] = json::Value(vmhwm_kib * 1024LL);
        mt["child_rss_method"] = json::Value("linux_proc_self_status_vmhwm");
    }
    root_out["macro_timing"] = mt;
}

} // namespace

static json::Value if3_digest_json(const if3::StepResult& stats) {
    auto out = json::Value::make_object();
    out["n_entered"] = unsigned_json(stats.n_entered);
    out["n_exited"] = unsigned_json(stats.n_exited);
    out["digest"]["count"] = unsigned_json(stats.count);
    out["digest"]["sum_h1"] = json::Value(if3::hex64(stats.sum_h1));
    out["digest"]["xor_h2"] = json::Value(if3::hex64(stats.xor_h2));
    return out;
}

static bool matches_if4_case(std::string_view id, uint32_t k) noexcept {
    const auto dataset_end = id.find("__");
    if (dataset_end == 0 || dataset_end == std::string_view::npos) return false;
    const auto query_begin = dataset_end + 2;
    const auto query_end = id.find("__k", query_begin);
    if (query_end == query_begin || query_end == std::string_view::npos ||
        id.find("__", query_begin) != query_end) return false;
    const auto threshold = id.substr(query_end + 3);
    uint32_t declared = 0;
    const auto parsed = std::from_chars(threshold.data(), threshold.data() + threshold.size(), declared);
    return parsed.ec == std::errc{} && parsed.ptr == threshold.data() + threshold.size() && declared == k;
}

struct If4Step {
    char op;
    uint64_t elapsed;
    if3::StepResult result;
};

static void write_if4(const std::string& path, const std::vector<If4Step>& steps,
                      const json::Value& summary) {
    NativeReportFile target;
    std::ofstream file(target.create(path));
    file.imbue(std::locale::classic());
    file.exceptions(std::ios::badbit | std::ios::failbit);
    for (size_t i = 0; i < steps.size(); ++i) {
        const auto& step = steps[i];
        const auto& r = step.result;
        // IF-4 expects JSON integers even for uint64 values above INT64_MAX.
        file << "{\"type\":\"step\",\"step_index\":" << i << ",\"op\":\"" << step.op
             << "\",\"t_step_ns\":" << step.elapsed << ",\"n_entered\":" << r.n_entered
             << ",\"n_exited\":" << r.n_exited << ",\"digest\":{\"count\":" << r.count
             << ",\"sum_h1\":\"" << if3::hex64(r.sum_h1) << "\",\"xor_h2\":\""
             << if3::hex64(r.xor_h2) << "\"}}\n";
    }
    auto summary_line = json::serialize(summary, 0);
    // json_mini pretty-prints even at indent 0. Newlines in values are already escaped.
    summary_line.erase(std::remove(summary_line.begin(), summary_line.end(), '\n'), summary_line.end());
    file << summary_line << '\n';
    file.close();
}

static json::Value dm_b_counters(const DmBCounters& counters, DiagnosticCounter launches, bool profile) {
    auto out = json::Value::make_object();
    out["compatible_directed_anchors"] = counter_json(counters.compatible);
    out["representative_launches"] = counter_json(launches);
    out["representative_leaves"] = counter_json(counters.leaves);
    out["member_visits"] = counter_json(counters.visits);
    out["expanded_mappings_staged"] = counter_json(counters.staged);
    if (profile) {
        out["dispatch_ns"] = counter_json(counters.dispatch_ns);
        out["expansion_ns"] = counter_json(counters.expansion_ns);
    }
    return out;
}

static void describe_orbit_report(json::Value& dm, const OrbitReport& report) {
    const char* statuses[] = {"DISABLED", "COMPLETE", "FALLBACK_CAP",
                              "FALLBACK_OPTIONAL_ALLOCATION", "INTEGRITY_FAILURE"};
    const char* stages[] = {"NONE", "QUERY", "ENUMERATION", "PARTITION", "WITNESSES", "CERTIFICATE"};
    const char* caps[] = {"NONE", "QUERY_VERTICES", "ASSIGNMENTS", "AUTOMORPHISMS", "PAIR_CHECKS",
                          "ANCHOR_IMAGES", "WORK", "BYTES"};
    dm["metadata_status"] = json::Value(statuses[static_cast<size_t>(report.status)]);
    dm["stage"] = json::Value(stages[static_cast<size_t>(report.stage)]);
    dm["cap"] = json::Value(caps[static_cast<size_t>(report.cap)]);
    auto limits = json::Value::make_object();
    limits["max_query_vertices"] = unsigned_json(OrbitLimits::max_query_vertices);
    limits["assignments"] = unsigned_json(report.limits.assignments);
    limits["automorphisms"] = unsigned_json(report.limits.automorphisms);
    limits["pair_checks"] = unsigned_json(report.limits.pair_checks);
    limits["anchor_images"] = unsigned_json(report.limits.anchor_images);
    limits["work"] = unsigned_json(report.limits.work);
    limits["bytes"] = unsigned_json(report.limits.bytes);
    dm["limits"] = std::move(limits);
    auto counts = json::Value::make_object();
    counts["assignments"] = unsigned_json(report.assignments);
    counts["automorphisms"] = unsigned_json(report.automorphisms);
    counts["pair_checks"] = unsigned_json(report.pair_checks);
    counts["anchor_images"] = unsigned_json(report.anchor_images);
    counts["work"] = unsigned_json(report.work);
    counts["peak_bytes"] = unsigned_json(report.peak_bytes);
    dm["counts"] = std::move(counts);
}

int run_workload_with_options(
    const HarnessOptions& requested_opts,
    BoundaryObserverFn observer,
    void* observer_ctx
) {
    HarnessOptions opts = requested_opts;
    const bool if4 = !opts.if4_run_id.empty();
    // IF-4 runs are bounded by the supervisor's time limit like E1/E2, not by a per-update work cap.
    if (if4) opts.order_c_step_limit = std::numeric_limits<uint64_t>::max();
    // Vertex-by-signature index; the 256 MiB research default must not silently switch NLF off.
    if (if4 && !opts.cli_max_nlf_memory_mib_set) opts.max_nlf_memory_mib = 4096;
    if (opts.fused_validation && (opts.engine_str != "m2" || opts.nlf_mode != NlfMode::NONE ||
        opts.neighbor_mode != NeighborMode::LEGACY || opts.validate_only || if4 ||
        !opts.if4_case_id.empty() || opts.if4_step_limit ||
        !opts.if4_binding_path.empty() || !opts.if4_binding_sha256.empty())) {
        std::cerr << "Error: Fused validation requires M2, NLF NONE, neighbor LEGACY and non-IF4 execution\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    }
    if (opts.static_frontier && (opts.engine_str != "m2" || opts.nlf_mode != NlfMode::NONE ||
        opts.neighbor_mode != NeighborMode::LEGACY || opts.validate_only || if4 ||
        !opts.if4_binding_path.empty() || !opts.if4_binding_sha256.empty())) {
        std::cerr << "Error: Static frontier requires M2, NLF NONE, neighbor LEGACY and non-IF4 execution\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    }
    if (opts.order_c && (opts.static_frontier || opts.engine_str != "m2" ||
        opts.neighbor_mode != NeighborMode::LEGACY || opts.validate_only)) {
        std::cerr << "Error: ORDER-C requires M2 and neighbor LEGACY\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    }
    if (opts.order_c_memo && (!opts.order_c || opts.fused_validation)) {
        std::cerr << "Error: Bounded M5 requires ORDER-C and legacy candidate validation\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    }
    const bool bound_if4 = !opts.if4_binding_path.empty();
    if (bound_if4 != !opts.if4_binding_sha256.empty() || (bound_if4 && !if4)) {
        std::cerr << "IF4_BINDING_REQUIRED_PAIR\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    }
    if (if4 != !opts.if4_case_id.empty() || (!if4 && opts.if4_step_limit) ||
        (opts.if4_step_limit && *opts.if4_step_limit == 0) ||
        (if4 && (opts.if3_digest || opts.anchor_mode != AnchorMode::DM_B ||
                 opts.resource_policy != ResourcePolicy::FULL ||
                 opts.memory_limit_mib || opts.wall_timeout_seconds || opts.cli_max_work_set ||
                 opts.continue_on_error || opts.validate_only || opts.profile_flag_seen ||
                 opts.profiling_enabled || !opts.profile_output_path.empty()))) {
        std::cerr << "IF4 output requires run/case IDs, active DM-B, FULL and no finite RF44 limits, recovery or profile\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    }
    // An IF-4 report is labelled with --if4-engine, so the name must match the requested variant.
    if (if4) {
        const bool order_c_m5 = opts.order_c && opts.order_c_memo;
        const bool residual = opts.nlf_mode == NlfMode::RESIDUAL;
        const char* expected =
            !opts.order_c && opts.nlf_mode == NlfMode::NONE ? "E2" :
            order_c_m5 && opts.nlf_mode == NlfMode::NONE ? "E2-OC" :
            !opts.order_c && residual ? "E2-GV" :
            order_c_m5 && residual ? "E2-OC-GV" : nullptr;
        if (!expected || opts.if4_engine != expected) {
            std::cerr << "IF4_ENGINE_CONFIGURATION_MISMATCH: --if4-engine " << opts.if4_engine << ", requested configuration is "
                      << (expected ? expected : "not a registered variant") << "\n";
            return static_cast<int>(ExitCode::CLI_ARG_ERROR);
        }
    }
    const bool request_dm_b = opts.anchor_mode == AnchorMode::DM_B;
    if (opts.anchor_mode != AnchorMode::LEGACY && !request_dm_b) {
        std::cerr << "Invalid anchor mode\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    }
    if (request_dm_b && (opts.engine_str != "m2" ||
                         opts.neighbor_mode != NeighborMode::LEGACY || opts.validate_only)) {
        std::cerr << "DM-B requires matching with M2 and neighbor LEGACY\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    }
    if (opts.output_path.empty()) {
        std::cerr << "Error: --output is required.\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    }
    if (if4 && std::string_view(opts.output_path).substr(opts.output_path.find_last_of('/') + 1) !=
                   opts.if4_run_id + ".run.jsonl") {
        std::cerr << "IF4 output name must be <run_id>.run.jsonl\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    }
    if (!opts.profile_output_path.empty() && opts.profile_output_path == opts.output_path) {
        std::cerr << "Error: --profile-output path cannot be identical to --output path\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    }
    InputMode input_mode;
    ResolvedResources resources;
    try {
        resources = resolve_resources(opts);
        input_mode = resolve_and_validate_input_mode(opts);
        if (input_mode != InputMode::LEGACY_JSON) {
            opts.resource_limits = resolve_native_admission(opts);
        }
    } catch (const NativeCliConflictException& e) {
        std::cerr << "Error: " << e.what() << "\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    }
    const bool legacy_json = input_mode == InputMode::LEGACY_JSON;

    const EngineType engine_type = EngineType::M2;

    if (!is_supported_neighbor_mode(engine_type, opts.nlf_mode, opts.neighbor_mode)) {
        std::cerr << "Error: Neighbor buffer/merge mode requires M2 with NLF NONE.\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    }

    bool profiling_enabled = opts.profiling_enabled;
    bool deep_diagnostics_enabled = true;
    if (opts.execution_purpose == ExecutionPurpose::PERFORMANCE) {
        if (opts.profile_flag_seen || !opts.profile_output_path.empty()) {
            std::cerr << "Error: --profile / --profile-output cannot be used with --execution-purpose performance (PROFILE_OFF required)\n";
            return static_cast<int>(ExitCode::CLI_ARG_ERROR);
        }
        profiling_enabled = false;
        deep_diagnostics_enabled = false;
    } else if (opts.execution_purpose == ExecutionPurpose::DIAGNOSTIC) {
        profiling_enabled = true;
        deep_diagnostics_enabled = false;
    } else {
        deep_diagnostics_enabled = true;
    }

    try {
        apply_process_caps(resources, opts.apply_process_limits);
    } catch (const std::exception& e) {
        std::cerr << "Resource containment error: " << e.what() << "\n";
        return static_cast<int>(ExitCode::RESOURCE_LIMIT_ERROR);
    }

    RunProfiling run_profiling;
    run_profiling.enabled = profiling_enabled;
    MacroTiming macro_timing;
    ProfilingTimePoint run_wall_t0 = ProfilingClock::now();

    notify_observer(observer, MeasurementStage::PARSE_START, 0, observer_ctx);
    ProfilingTimePoint parse_t0 = ProfilingClock::now();
    std::string input_src;
    std::string input_sha256;
    if (legacy_json) {
        std::ifstream in_file(opts.workload_path, std::ios::in | std::ios::binary);
        if (!in_file.is_open()) {
            std::cerr << "Error: Cannot open workload file: " << opts.workload_path << "\n";
            return static_cast<int>(ExitCode::IO_ERROR);
        }
        try {
            input_src.assign(std::istreambuf_iterator<char>(in_file), std::istreambuf_iterator<char>());
        } catch (const std::bad_alloc&) {
            std::cerr << "RESOURCE_LIMIT_ERROR: unable to read workload within available address space\n";
            return static_cast<int>(ExitCode::RESOURCE_LIMIT_ERROR);
        }
        input_sha256 = compute_sha256_hex(input_src);
    }

    json::Value root_out = json::Value::make_object();
    root_out["schema_version"] = json::Value("1.1.0");
    root_out["semantics_version"] = json::Value("D-R-1.0");
    if (legacy_json) root_out["raw_input_sha256"] = json::Value(input_sha256);
    if (opts.if3_digest) root_out["if3_digest_version"] = json::Value(std::string(if3::digest_version));
    root_out["engine_name"] = json::Value(opts.engine_str);
    root_out["engine"] = json::Value(opts.engine_str);
    root_out["case_id"] = json::Value("UNKNOWN");
    root_out["status"] = json::Value("FAIL");
    root_out["configuration_initialized"] = json::Value(false);
    root_out["neighbor_configuration_version"] = json::Value(2);
    root_out["error_category"] = json::Value("NONE");
    root_out["error_message"] = json::Value("");
    root_out["steps"] = json::Value::make_array();


    json::Value exec_init = json::Value::make_object();
    exec_init["total_steps"] = json::Value(static_cast<int64_t>(0));
    exec_init["attempted_steps"] = json::Value(static_cast<int64_t>(0));
    exec_init["committed_steps"] = json::Value(0);
    exec_init["delivered_steps"] = json::Value(0);
    exec_init["completed_steps"] = json::Value(static_cast<int64_t>(0));
    exec_init["failed_steps"] = json::Value(static_cast<int64_t>(0));
    exec_init["unattempted_steps"] = json::Value(static_cast<int64_t>(0));
    root_out["execution"] = exec_init;
    if (request_dm_b) {
        auto dm = json::Value::make_object();
        dm["schema_version"] = json::Value(1);
        dm["requested_mode"] = json::Value("dm-b");
        dm["effective_mode"] = json::Value();
        dm["metadata_status"] = json::Value("NOT_ATTEMPTED");
        for (const char* key : {"stage", "cap", "limits", "counts", "fallback_reason", "cumulative_counters"}) {
            dm[key] = json::Value();
        }
        dm["scratch_bytes"] = json::Value(0);
        dm["work_schedule_version"] = json::Value("dm-b-work-v1");
        dm["counters_available"] = json::Value(false);
        root_out["dm_b"] = std::move(dm);
    }

    root_out["work_budget"] = report_work_budget(resources, opts);
    if (resources.full) root_out["resource_policy"] = report_full_resources(resources, opts, legacy_json);

    ExitCode final_exit_code = ExitCode::SUCCESS;
    size_t attempted_steps = 0;
    size_t committed_steps = 0;
    std::vector<std::string> serialized_steps;
    bool continue_on_error = opts.continue_on_error;
    const auto fatal_delivery = [&](const char* detail) {
        std::fprintf(stderr, "Fatal RESULT_DELIVERY_ERROR: %s (attempted_steps=%zu committed_steps=%zu)\n",
                     detail, attempted_steps, committed_steps);
    };

    const char* input_phase = "TEXT_CODEC_STREAM";
    try {
        CommonWorkloadInput input;
        json::Value root_in;
        if (legacy_json) {
            root_in = json::Parser::parse(input_src);
        } else {
            input = load_common_workload_input(opts);
            attach_native_provenance(root_out, input.provenance, input.ordering_policy);
            root_out["text_parse_status"] = json::Value("PASS");
            if (input.provenance.has_codec) root_out["codec_validation_status"] = json::Value("PASS");
            if (input.provenance.peak_edges_checked) root_out["stream_validation_status"] = json::Value("PASS");
            if (opts.validate_only) root_out["matching_status"] = json::Value("MATCHING_NOT_RUN");
            if (!opts.test_fault_tag.empty() && opts.test_fault_step >= input.updates.size()) {
                throw NativeCliConflictException("Test fault step is outside the stream");
            }
        }
        ProfilingTimePoint parse_t1 = ProfilingClock::now();
        run_profiling.input_parsing_ns = std::chrono::duration_cast<ProfilingNanoseconds>(parse_t1 - parse_t0).count();
        macro_timing.input_parsing_ns = run_profiling.input_parsing_ns;
        notify_observer(observer, MeasurementStage::PARSE_END, 0, observer_ctx);

        std::string case_id = legacy_json
            ? (root_in.contains("case_id") ? root_in["case_id"].as_string() : "unknown")
            : input.case_id;
        root_out["case_id"] = json::Value(case_id);

        if (!legacy_json) continue_on_error = input.continue_on_error;
        if (root_in.contains("continue_on_error")) {
            if (!root_in["continue_on_error"].is_bool()) {
                throw std::invalid_argument("Field 'continue_on_error' must be boolean, got non-boolean type");
            }
            if (root_in["continue_on_error"].as_bool()) {
                continue_on_error = true;
            }
        }
        if (root_in.contains("allow_recovery")) {
            if (!root_in["allow_recovery"].is_bool()) {
                throw std::invalid_argument("Field 'allow_recovery' must be boolean, got non-boolean type");
            }
            if (root_in["allow_recovery"].as_bool()) {
                continue_on_error = true;
            }
        }

        if (!legacy_json || (root_in.contains("updates") && root_in["updates"].is_array())) {
            int64_t total_u = static_cast<int64_t>(legacy_json ? root_in["updates"].as_array().size() : input.updates.size());
            root_out["execution"]["total_steps"] = json::Value(total_u);
            root_out["execution"]["unattempted_steps"] = json::Value(total_u);
        }

        uint32_t k = input.k;
        if (root_in.contains("k")) {
            const auto& k_val = root_in["k"];
            if (!k_val.is_int()) {
                throw std::invalid_argument("Field 'k' must be integer, got non-integer type (boolean/float/string rejected)");
            }
            int64_t raw_k = k_val.as_int();
            if (raw_k < 0) {
                throw std::invalid_argument("Negative threshold k rejected: " + std::to_string(raw_k));
            }
            if (static_cast<uint64_t>(raw_k) > std::numeric_limits<uint32_t>::max()) {
                throw std::invalid_argument("Threshold k exceeds uint32 range: " + std::to_string(raw_k));
            }
            k = static_cast<uint32_t>(raw_k);
        }

        if (if4 && !matches_if4_case(opts.if4_case_id, k)) {
            throw NativeCliConflictException("IF4 case ID must be <dataset>__<Q>__k<workload threshold>");
        }
        ResourceLimit workload_work;
        if (input.workload_max_work_set) workload_work = input.workload_max_work;
        if (root_in.contains("max_work")) {
            const auto& mw_val = root_in["max_work"];
            if (!mw_val.is_int()) {
                throw std::invalid_argument("Field 'max_work' must be integer, got non-integer type");
            }
            int64_t raw_mw = mw_val.as_int();
            if (raw_mw <= 0) {
                throw std::invalid_argument("Negative max_work rejected: " + std::to_string(raw_mw));
            }
            workload_work = static_cast<uint64_t>(raw_mw);
        }
        if (workload_work && opts.cli_work_unlimited) {
            throw NativeCliConflictException("--max-work unlimited conflicts with the workload's finite max_work");
        }
        resources.workload_constraint_known = true;
        resources.resolve_work(workload_work);
        root_out["work_budget"] = report_work_budget(resources, opts);

        // Pre-loop Initialization (Codec + Graph + Query Plan + Sink + Streaming Engine + NLF Index)
        notify_observer(observer, MeasurementStage::INIT_START, 0, observer_ctx);
        ProfilingTimePoint init_wall_t0 = ProfilingClock::now();

        auto& codec = input.codec;
        std::vector<int64_t> q_ext_vids;
        std::vector<TypedLabel> q_v_labels;
        struct ExtEdge { int64_t u; int64_t v; TypedLabel label; };
        std::vector<ExtEdge> q_ext_edges;
        if (legacy_json) {
            if (!root_in.contains("query")) {
                throw std::invalid_argument("Workload missing required 'query' object");
            }
            const auto& q_obj = root_in["query"];
            const auto& q_v_arr = q_obj["vertices"].as_array();
            const auto& q_e_arr = q_obj["edges"].as_array();
            const auto query_index_cap = static_cast<size_t>(std::numeric_limits<int>::max());
            if (q_v_arr.size() > query_index_cap || q_e_arr.size() > query_index_cap) {
                throw NativeResourceLimitException("Legacy query exceeds native query index capacity");
            }

            for (const auto& v : q_v_arr) {
                if (!v.contains("id") || !v["id"].is_int()) {
                    throw std::invalid_argument("Query vertex 'id' must be an integer");
                }
                int64_t vid = v["id"].as_int();
                TypedLabel lbl = parse_typed_label(v["label"]);
                q_ext_vids.push_back(vid);
                q_v_labels.push_back(lbl);
                codec.intern_query_vertex(vid);
                codec.intern_vertex_label(lbl);
            }

            for (const auto& e : q_e_arr) {
                if (!e.contains("u") || !e["u"].is_int() || !e.contains("v") || !e["v"].is_int()) {
                    throw std::invalid_argument("Query edge endpoints 'u' and 'v' must be integers");
                }
                int64_t u = e["u"].as_int();
                int64_t v = e["v"].as_int();
                TypedLabel lbl = parse_typed_label(e["label"]);
                q_ext_edges.push_back({u, v, lbl});
                codec.intern_edge_label(lbl);
            }

        }

        notify_observer(observer, MeasurementStage::GRAPH_INIT_START, 0, observer_ctx);
        ProfilingTimePoint ginit_t0 = ProfilingClock::now();
        input_phase = "GRAPH_INIT";
        ApxAuthoritativeGraph graph;
        auto& base_vertices = input.base_vertices;
        auto& base_edges = input.base_edges;
        if (legacy_json) {
            if (!root_in.contains("initial_graph")) {
                throw std::invalid_argument("Workload missing required 'initial_graph' object");
            }
            const auto& init_g = root_in["initial_graph"];
            const auto& init_v_arr = init_g["vertices"].as_array();
            const auto& init_e_arr = init_g["edges"].as_array();

            if (resources.full) ApxTypedCodec::check_capacity_limits(init_v_arr.size(), init_e_arr.size());
            base_vertices.reserve(init_v_arr.size());
            for (const auto& v : init_v_arr) {
                if (!v.contains("id") || !v["id"].is_int()) {
                    throw std::invalid_argument("Initial graph vertex 'id' must be an integer");
                }
                int64_t vid = v["id"].as_int();
                TypedLabel lbl = parse_typed_label(v["label"]);
                uint32_t dense_u = codec.intern_data_vertex(vid);
                uint32_t dense_lbl = codec.intern_vertex_label(lbl);
                base_vertices.emplace_back(dense_u, dense_lbl);
            }

            base_edges.reserve(init_e_arr.size());
            for (const auto& e : init_e_arr) {
                if (!e.contains("u") || !e["u"].is_int() || !e.contains("v") || !e["v"].is_int()) {
                    throw std::invalid_argument("Initial graph edge endpoints 'u' and 'v' must be integers");
                }
                int64_t u = e["u"].as_int();
                int64_t v = e["v"].as_int();
                TypedLabel lbl = parse_typed_label(e["label"]);
                uint32_t dense_u = codec.intern_data_vertex(u);
                uint32_t dense_v = codec.intern_data_vertex(v);
                uint32_t dense_lbl = codec.intern_edge_label(lbl);
                base_edges.emplace_back(dense_u, dense_v, dense_lbl);
            }

        }

        std::string graph_identity;
        if (bound_if4) {
            std::vector<if4_binding::Vertex> vertices;
            std::vector<if4_binding::Edge> edges;
            vertices.reserve(base_vertices.size());
            edges.reserve(base_edges.size());
            for (const auto& [u, l] : base_vertices)
                vertices.emplace_back(codec.decode_data_vertex(u), codec.decode_vertex_label(l));
            for (const auto& [u, v, l] : base_edges)
                edges.emplace_back(codec.decode_data_vertex(u), codec.decode_data_vertex(v), codec.decode_edge_label(l));
            graph_identity = compute_sha256_hex(if4_binding::graph_bytes(std::move(vertices), std::move(edges)));
        }
        graph.load_baseline(base_vertices, base_edges);
        if (!legacy_json) {
            decltype(input.base_vertices){}.swap(base_vertices);
            decltype(input.base_edges){}.swap(base_edges);
            root_out["graph_init_status"] = json::Value("PASS");
        }
        ProfilingTimePoint ginit_t1 = ProfilingClock::now();
        run_profiling.graph_init_ns = std::chrono::duration_cast<ProfilingNanoseconds>(ginit_t1 - ginit_t0).count();
        macro_timing.graph_init_ns = run_profiling.graph_init_ns;
        notify_observer(observer, MeasurementStage::GRAPH_INIT_END, 0, observer_ctx);

        notify_observer(observer, MeasurementStage::QUERY_PREP_START, 0, observer_ctx);
        ProfilingTimePoint qp_t0 = ProfilingClock::now();
        input_phase = "QUERY_PLAN";
        auto& q_dense_vlabels = input.q_dense_vlabels;
        auto& q_dense_edges = input.q_dense_edges;
        uint32_t num_q = input.num_q_vertices;
        if (legacy_json) {
            num_q = static_cast<uint32_t>(q_ext_vids.size());
            q_dense_vlabels.assign(num_q, 0);
            for (size_t i = 0; i < q_ext_vids.size(); ++i) {
                uint32_t dense_u = codec.get_query_vertex(q_ext_vids[i]);
                q_dense_vlabels[dense_u] = codec.get_vertex_label_id(q_v_labels[i]);
            }

            q_dense_edges.reserve(q_ext_edges.size());
            for (const auto& e : q_ext_edges) {
                uint32_t dense_u = codec.get_query_vertex(e.u);
                uint32_t dense_v = codec.get_query_vertex(e.v);
                uint32_t dense_lbl = codec.get_edge_label_id(e.label);
                q_dense_edges.push_back({dense_u, dense_v, dense_lbl});
            }

        }

        std::vector<uint32_t> canonical_order = codec.get_query_canonical_order();

        ApxQueryPlan query_builder;
        query_builder.build(num_q, q_dense_vlabels, q_dense_edges, canonical_order, k);
        if (input.provenance.has_expected_lambda && query_builder.get_lambda() != input.provenance.expected_lambda) {
            throw std::invalid_argument("Manifest lambda does not match native query plan");
        }
        const ApxQueryPlan query_plan(std::move(query_builder));
        if (if4) {
            const std::string_view id = opts.if4_case_id;
            const auto begin = id.find("__") + 2;
            const auto name = id.substr(begin, id.find("__k", begin) - begin);
            if ((name == "k4" || name == "diamond" || !bound_if4) &&
                !if4_binding::topology_matches(name, query_plan))
                throw NativeCliConflictException("IF4_QUERY_TOPOLOGY_MISMATCH");
        }
        if (!legacy_json) root_out["query_plan_status"] = json::Value("PASS");
        input_phase = "ENGINE_INIT";
        ProfilingTimePoint qp_t1 = ProfilingClock::now();
        run_profiling.query_prep_ns = std::chrono::duration_cast<ProfilingNanoseconds>(qp_t1 - qp_t0).count();
        macro_timing.query_prep_ns = run_profiling.query_prep_ns;
        notify_observer(observer, MeasurementStage::QUERY_PREP_END, 0, observer_ctx);

        notify_observer(observer, MeasurementStage::ENGINE_INIT_START, 0, observer_ctx);
        ProfilingTimePoint eng_t0 = ProfilingClock::now();
        size_t max_nlf_memory_bytes = static_cast<size_t>(opts.max_nlf_memory_mib) * BYTES_PER_MIB;
        const auto tuple_mode = if4 ? TupleResultMode::digest_only :
            opts.if3_digest ? TupleResultMode::explicit_and_digest : TupleResultMode::explicit_only;
        ApxTupleSink sink(codec, canonical_order, tuple_mode);
        ApxStreamingEngine streaming_engine(
            graph, codec, sink, query_plan, engine_type, resources.effective_work,
            opts.nlf_mode, max_nlf_memory_bytes, opts.neighbor_mode
        );
        streaming_engine.set_profiling_enabled(profiling_enabled);
        const char* dm_b_fallback = nullptr;
        if (request_dm_b) {
            const auto prep_start = profiling_enabled ? ProfilingClock::now() : ProfilingTimePoint{};
            const auto prep = NativeDmBAccess::initialize(streaming_engine);
            const auto prep_ns = profiling_enabled ? std::chrono::duration_cast<ProfilingNanoseconds>(
                ProfilingClock::now() - prep_start).count() : 0;
            auto& dm = root_out["dm_b"];
            describe_orbit_report(dm, prep.report);
            if (profiling_enabled) dm["metadata_prepare_ns"] = unsigned_json(prep_ns);
            if (prep.integrity_failure) {
                const auto total = legacy_json ? root_in["updates"].as_array().size() : input.updates.size();
                root_out["execution"]["total_steps"] = unsigned_json(total);
                root_out["execution"]["unattempted_steps"] = unsigned_json(total);
                throw DmBInitIntegrityFailure{};
            }
            dm_b_fallback = prep.fallback;
            dm["effective_mode"] = json::Value(dm_b_fallback ? "legacy" : "dm-b");
            dm["scratch_bytes"] = unsigned_json(prep.scratch_bytes);
            if (dm_b_fallback) dm["fallback_reason"] = json::Value(dm_b_fallback);
            dm["counters_available"] = json::Value(streaming_engine.dm_b_active());
        }
        if (opts.static_frontier) {
            const auto start = profiling_enabled ? ProfilingClock::now() : ProfilingTimePoint{};
            const auto report = NativeDmBAccess::initialize_frontier(streaming_engine);
            auto& out = root_out["frontier_order"];
            const bool active = report.status == FrontierStatus::COMPLETE;
            const char* status = active ? "COMPLETE" : report.status == FrontierStatus::CAP ? "CAP" :
                report.status == FrontierStatus::OPTIONAL_ALLOC ? "OPTIONAL_ALLOC" : "INTEGRITY";
            out["requested"] = json::Value("static");
            out["effective"] = json::Value(active ? "static" : "legacy");
            out["requested_anchor"] = json::Value(request_dm_b ? "dm-b" : "legacy");
            out["effective_anchor"] = json::Value(streaming_engine.dm_b_active() ? "dm-b" : "legacy");
            out["build_status"] = json::Value(status);
            out["fallback_reason"] = active ? json::Value() : json::Value(status);
            out["rows"] = unsigned_json(report.rows);
            out["entries"] = unsigned_json(report.entries);
            out["peak_bytes"] = unsigned_json(report.peak_bytes);
            out["work"] = unsigned_json(report.work);
            if (profiling_enabled) out["prepare_ns"] = unsigned_json(
                std::chrono::duration_cast<ProfilingNanoseconds>(ProfilingClock::now() - start).count());
            if (report.status == FrontierStatus::INTEGRITY) {
                out["effective"] = json::Value();
                out["fallback_reason"] = json::Value();
                throw FrontierInitIntegrityFailure{};
            }
        }
        if (opts.order_c) {
            const auto start = profiling_enabled ? ProfilingClock::now() : ProfilingTimePoint{};
            using Status = OrderCScratch::Status;
            const auto status = NativeDmBAccess::initialize_order_c(streaming_engine, opts);
            const auto memo_status = opts.order_c_memo ?
                NativeDmBAccess::initialize_order_c_memo(streaming_engine, opts) : OrderCMemoStatus::OFF;
            const auto ns = profiling_enabled ? std::chrono::duration_cast<ProfilingNanoseconds>(
                ProfilingClock::now() - start).count() : 0;
            auto& out = root_out["frontier_order"];
            const bool active = status == Status::COMPLETE;
            const bool fallback = status == Status::CAP || status == Status::OPTIONAL_ALLOC;
            const char* name = active ? "COMPLETE" : status == Status::CAP ? "CAP" :
                status == Status::OPTIONAL_ALLOC ? "OPTIONAL_ALLOC" : "INTEGRITY";
            out["requested"] = json::Value("order-c");
            out["effective"] = active ? json::Value("order-c") : fallback ? json::Value("legacy") : json::Value();
            out["requested_anchor"] = json::Value(request_dm_b ? "dm-b" : "legacy");
            out["effective_anchor"] = json::Value(streaming_engine.dm_b_active() ? "dm-b" : "legacy");
            out["build_status"] = json::Value(name);
            out["fallback_reason"] = fallback ? json::Value(name) : json::Value();
            out["degree_strategy"] = active ? json::Value("A1") : json::Value();
            const bool memo_active = memo_status == OrderCMemoStatus::ACTIVE;
            out["work_schedule"] = json::Value(memo_active ? "order-c-v2-memo" : "order-c-v1");
            auto& memo_out = out["memo"];
            const char* memo_name = "OFF";
            switch (memo_status) {
                case OrderCMemoStatus::OFF: break;
                case OrderCMemoStatus::ACTIVE: memo_name = "ACTIVE"; break;
                case OrderCMemoStatus::A1_UNAVAILABLE: memo_name = "A1_UNAVAILABLE"; break;
                case OrderCMemoStatus::COMBINED_CAP: memo_name = "COMBINED_CAP"; break;
                case OrderCMemoStatus::OPTIONAL_ALLOC: memo_name = "OPTIONAL_ALLOC"; break;
            }
            memo_out["requested"] = json::Value(opts.order_c_memo ? "bounded-m5" : "off");
            memo_out["effective"] = json::Value(memo_active ? "bounded-m5" : "off");
            memo_out["build_status"] = json::Value(memo_name);
            memo_out["disabled_reason"] = opts.order_c_memo && !memo_active ? json::Value(memo_name) : json::Value();
            memo_out["slots"] = unsigned_json(memo_active ? BoundedDegreeMemo::slots : 0);
            memo_out["admission_capacity"] = unsigned_json(memo_active ? BoundedDegreeMemo::capacity : 0);
            memo_out["init_touches"] = unsigned_json(memo_active ? BoundedDegreeMemo::slots : 0);
            memo_out["storage_bytes"] = unsigned_json(memo_active ? sizeof(BoundedDegreeMemo) : 0);
            memo_out["combined_admitted_bytes"] = unsigned_json(memo_active ?
                BoundedDegreeMemo::admitted_bytes(num_q) : active ? OrderCScratch::accounted_bytes(num_q) : 0);
            out["step_work_limit"] = unsigned_json(opts.order_c_step_limit);
            out["scratch_bytes"] = unsigned_json(active ? OrderCScratch::accounted_bytes(num_q) : 0);
            out["initialization_touches"] = unsigned_json(active ? num_q : 0);
            if (profiling_enabled) out["prepare_ns"] = unsigned_json(ns);
            if (!active && !fallback) {
                const auto total = legacy_json ? root_in["updates"].as_array().size() : input.updates.size();
                root_out["execution"]["total_steps"] = unsigned_json(total);
                root_out["execution"]["unattempted_steps"] = unsigned_json(total);
                throw OrderCInitIntegrityFailure{};
            }
        }
        if (opts.fused_validation) {
            const auto status = NativeDmBAccess::initialize_fcm(streaming_engine, opts.fcm_step_limit);
            const bool active = status == FcmStatus::COMPLETE;
            const bool capped = status == FcmStatus::CAP;
            auto& out = root_out["candidate_validation"];
            out["requested"] = json::Value("fused");
            out["effective"] = active ? json::Value("fused") : capped ? json::Value("legacy") : json::Value();
            out["build_status"] = json::Value(active ? "COMPLETE" : capped ? "CAP" : "INTEGRITY");
            out["fallback_reason"] = capped ? json::Value("QUERY_VERTEX_CAP") : json::Value();
            out["requested_anchor"] = json::Value(request_dm_b ? "dm-b" : "legacy");
            out["effective_anchor"] = json::Value(streaming_engine.dm_b_active() ? "dm-b" : "legacy");
            out["requested_frontier"] = json::Value(opts.order_c ? "order-c" : opts.static_frontier ? "static" : "legacy");
            out["effective_frontier"] = opts.order_c || opts.static_frontier ?
                root_out["frontier_order"]["effective"] : json::Value("legacy");
            out["query_cap"] = unsigned_json(FcmWork::query_cap);
            out["stage_capacity"] = unsigned_json(FcmWork::stage_capacity);
            out["frame_record_bytes"] = unsigned_json(active ? FcmWork::stage_capacity * sizeof(uint32_t) : 0);
            out["work_schedule"] = json::Value("fcm-v1");
            out["requested_step_work_limit"] = unsigned_json(opts.fcm_step_limit);
            out["effective_step_work_limit"] = active ? unsigned_json(opts.fcm_step_limit) : json::Value();
            if (!active && !capped) throw FcmInitIntegrityFailure{};
        }
        const auto report_fcm = [&] {
            if (!opts.fused_validation) return;
            const auto& totals = streaming_engine.fcm_totals();
            auto& out = root_out["candidate_validation"];
            out["work_units"] = counter_json(totals.charged);
            out["reserved_units"] = counter_json(totals.reserved);
            out["applied_units"] = counter_json(totals.applied);
            out["undone_units"] = counter_json(totals.undone);
            out["unused_reservation"] = counter_json(totals.unused);
            auto consumed = totals.applied;
            consumed += totals.undone;
            out["consumed_reservation"] = counter_json(consumed);
            out["incident_records"] = counter_json(totals.incident_records);
            out["incident_lookups"] = counter_json(totals.incident_lookups);
            out["staged_records"] = counter_json(totals.staged);
            out["rejected_staged_records"] = counter_json(totals.rejected_staged);
            out["incident_rejections"] = counter_json(totals.rejected);
            out["present_descents"] = counter_json(totals.descents);
            out["work_exhausted_steps"] = counter_json(totals.exhausted_steps);
        };
        const auto report_order_c = [&] {
            if (!opts.order_c) return;
            const OrderCWork empty;
            const auto* active = streaming_engine.order_c_totals();
            const auto& totals = active ? *active : empty;
            auto& out = root_out["frontier_order"];
            out["selector_calls"] = counter_json(totals.calls);
            out["selector_probes"] = counter_json(totals.probes);
            out["eligible_edges"] = counter_json(totals.eligible);
            out["singleton_skips"] = counter_json(totals.singletons);
            out["degree_reads"] = counter_json(totals.reads);
            out["within_selection_reuses"] = counter_json(totals.reuses);
            out["base_entries_scanned"] = counter_json(totals.base_entries);
            out["overlay_entries_scanned"] = counter_json(totals.overlay_entries);
            out["score_comparisons"] = counter_json(totals.comparisons);
            out["scratch_entries_cleared"] = counter_json(totals.cleared);
            out["work_units"] = counter_json(totals.total_units);
            out["work_exhausted_steps"] = counter_json(totals.exhausted_steps);
            const auto* memo = streaming_engine.order_c_memo();
            const OrderCMemoCounters empty_memo;
            const auto& m = memo ? memo->counters() : empty_memo;
            auto& memo_out = out["memo"];
            memo_out["callback_setups"] = counter_json(m.callbacks);
            memo_out["logical_degree_requests"] = counter_json(totals.reads);
            memo_out["hits"] = counter_json(m.hits);
            memo_out["misses"] = counter_json(m.misses);
            memo_out["cold_reads"] = counter_json(memo ? m.cold_reads : totals.reads);
            memo_out["hashes"] = counter_json(m.hashes);
            memo_out["bucket_probes"] = counter_json(m.probes);
            memo_out["key_collisions"] = counter_json(m.collisions);
            memo_out["capacity_bypasses"] = counter_json(m.capacity_bypasses);
            memo_out["probe_limit_bypasses"] = counter_json(m.probe_bypasses);
            memo_out["slot_publications"] = counter_json(m.publications);
            memo_out["touched_pushes"] = counter_json(m.touched_pushes);
            memo_out["reset_reservations"] = counter_json(m.reset_reservations);
            memo_out["actual_reset_touches"] = counter_json(m.reset_touches);
            memo_out["partial_read_aborts"] = memo ? counter_json(m.partial_read_aborts) : json::Value();
            memo_out["max_occupancy"] = unsigned_json(m.peak_occupancy);
            memo_out["memo_accounting_units"] = counter_json(m.accounting_units);
        };
        ProfilingTimePoint eng_t1 = ProfilingClock::now();
        run_profiling.engine_and_nlf_init_ns = std::chrono::duration_cast<ProfilingNanoseconds>(eng_t1 - eng_t0).count();
        macro_timing.engine_and_nlf_init_ns = run_profiling.engine_and_nlf_init_ns;
        notify_observer(observer, MeasurementStage::ENGINE_INIT_END, 0, observer_ctx);

        ProfilingTimePoint init_wall_t1 = ProfilingClock::now();
        macro_timing.initialization_wall_ns = std::chrono::duration_cast<ProfilingNanoseconds>(init_wall_t1 - init_wall_t0).count();
        notify_observer(observer, MeasurementStage::INIT_END, 0, observer_ctx);

        root_out["configuration_initialized"] = json::Value(true);
        root_out["requested_neighbor_mode"] = json::Value(neighbor_mode_name(opts.neighbor_mode));
        root_out["effective_neighbor_mode"] = json::Value(neighbor_mode_name(streaming_engine.get_neighbor_mode()));
        root_out["requested_nlf_mode"] = json::Value(nlf_mode_name(streaming_engine.get_requested_nlf_mode()));
        root_out["effective_nlf_mode"] = json::Value(nlf_mode_name(streaming_engine.get_effective_nlf_mode()));
        root_out["configuration_status"] = json::Value(streaming_engine.get_configuration_status());
        if (dm_b_fallback) {
            root_out["configuration_status"] = json::Value("REQUESTED_CONFIGURATION_UNAVAILABLE");
            root_out["fallback_reason"] = json::Value(dm_b_fallback);
        }
        if (!streaming_engine.get_fallback_reason().empty()) {
            root_out["fallback_reason"] = json::Value(streaming_engine.get_fallback_reason());
        }
        root_out["nlf_memory_limit_bytes"] = json::Value(static_cast<int64_t>(max_nlf_memory_bytes));
        if (streaming_engine.get_nlf_index()) {
            root_out["nlf_index_logical_bytes"] = json::Value(static_cast<int64_t>(streaming_engine.get_nlf_index()->logical_bytes()));
        } else {
            root_out["nlf_index_logical_bytes"] = json::Value(static_cast<int64_t>(0));
        }

        json::Value q_info = json::Value::make_object();
        q_info["vertices_count"] = json::Value(query_plan.get_vertices_count());
        q_info["edges_count"] = json::Value(query_plan.get_edges_count());
        q_info["computed_lambda"] = json::Value(query_plan.get_lambda());
        q_info["k"] = json::Value(query_plan.get_k());

        json::Value can_order_arr = json::Value::make_array();
        for (uint32_t dense_u : canonical_order) {
            can_order_arr.push_back(json::Value(codec.decode_query_vertex(dense_u)));
        }
        q_info["query_canonical_order"] = can_order_arr;
        root_out["query_info"] = q_info;
        root_out["computed_lambda"] = json::Value(query_plan.get_lambda());
        root_out["query_canonical_order"] = can_order_arr;

        if (legacy_json && (!root_in.contains("updates") || !root_in["updates"].is_array())) {
            throw std::invalid_argument("Workload missing required 'updates' array");
        }
        const auto* legacy_updates = legacy_json ? &root_in["updates"].as_array() : nullptr;
        const auto suffix_record = [&](size_t index) {
            return legacy_json ? unattempted_update(index, (*legacy_updates)[index])
                               : unattempted_common_update(index, input.updates[index]);
        };
        const size_t total_steps = opts.validate_only ? 0 : (legacy_json ? legacy_updates->size() : input.updates.size());
        if (total_steps > std::numeric_limits<uint32_t>::max()) {
            throw NativeResourceLimitException("Update count exceeds native step index capacity");
        }
        if (opts.validate_only) {
            root_out["input_stream_updates"] = json::Value(input.updates.size());
            root_out["matching_status"] = json::Value("MATCHING_NOT_RUN");
            root_out["stream_validation_status"] = json::Value(input.provenance.peak_edges_checked ? "PASS" : "STRUCTURAL_PASS");
        }
        input_phase = "EXECUTION";
        size_t delivered_steps = 0;
        size_t completed_steps = 0;
        size_t failed_steps = 0;
        if (!if4) serialized_steps.reserve(total_steps);

        std::string first_failing_error;
        const char* first_failing_category = "NONE";
        ExitCode first_failing_exit = ExitCode::SUCCESS;
        size_t first_failing_step = total_steps;
        bool delivery_failed = false;
        std::string delivery_error;
        const auto remember_failure = [&](size_t index, StepFailure failure, const std::string& message) {
            if (first_failing_step != total_steps) return;
            first_failing_step = index;
            first_failing_category = failure.category;
            first_failing_exit = failure.exit_code;
            first_failing_error = message;
        };

        size_t terminal_resource_step = total_steps;
        const char* terminal_resource_reason = nullptr;
        const auto record_step_failure = [&](size_t index, StepFailure failure, const std::string& message) {
            if (failure.resource_reason) {
                terminal_resource_step = index;
                terminal_resource_reason = failure.resource_reason;
            }
            remember_failure(index, failure, message);
        };

        const auto report_terminal_resource = [&] {
            // First-failure reporting (and delivery-error precedence) keeps its existing contract.
            if (terminal_resource_reason && (terminal_resource_step != first_failing_step || delivery_failed)) {
                json::Value terminal = json::Value::make_object();
                terminal["step_index"] = json::Value(terminal_resource_step);
                terminal["error_category"] = json::Value("RESOURCE_LIMIT_ERROR");
                terminal["reason"] = json::Value(terminal_resource_reason);
                root_out["terminal_resource_failure"] = std::move(terminal);
            }
        };

        auto apply_fault_hooks = [&](const std::string& fault_out) {
            using FaultPoint = ApxTransactionManager::FaultPoint;
            auto tx_fault = FaultPoint::NONE;
            auto m2_fault = M2FaultHook::NONE;
            if (fault_out == "BEFORE_MUTATION") tx_fault = FaultPoint::BEFORE_MUTATION;
            else if (fault_out == "BETWEEN_FORWARD_REVERSE_MUTATION") tx_fault = FaultPoint::BETWEEN_FORWARD_REVERSE_MUTATION;
            else if (fault_out == "ALLOCATION_FAILURE_MUTATION") tx_fault = FaultPoint::ALLOCATION_FAILURE_MUTATION;
            else if (fault_out == "AFTER_MUTATION") tx_fault = FaultPoint::AFTER_MUTATION;
            else if (fault_out == "DURING_CALLBACK") tx_fault = FaultPoint::DURING_CALLBACK;
            else if (fault_out == "AFTER_NLF_PREPARE") tx_fault = FaultPoint::AFTER_NLF_PREPARE;
            else if (fault_out == "AFTER_GRAPH_BEFORE_NLF") tx_fault = FaultPoint::AFTER_GRAPH_BEFORE_NLF;
            else if (fault_out == "AFTER_FIRST_NLF_CELL") tx_fault = FaultPoint::AFTER_FIRST_NLF_CELL;
            else if (fault_out == "BEFORE_PUBLISH") tx_fault = FaultPoint::BEFORE_PUBLISH;
            else if (fault_out == "AFTER_MISSING_COMMITMENT") m2_fault = M2FaultHook::AFTER_MISSING_COMMITMENT;
            else if (fault_out == "AFTER_VERTEX_ASSIGNMENT") m2_fault = M2FaultHook::AFTER_VERTEX_ASSIGNMENT;
            streaming_engine.get_tx_manager().set_fault_injection(tx_fault);
            streaming_engine.set_m2_fault_hook(m2_fault);
            return tx_fault != FaultPoint::NONE || m2_fault != M2FaultHook::NONE;
        };

        const auto execute_update = [&](const UpdateOperation& update, size_t index) {
            if ((input_mode == InputMode::RAW_TEXT || (legacy_json && resources.full))
                && update.op == UpdateOp::INSERT
                && graph.get_edges_count() >= opts.resource_limits.max_edges
                && update.ext_u != update.ext_v && codec.has_data_vertex(update.ext_u)
                && codec.has_data_vertex(update.ext_v)
                && !graph.has_edge(codec.get_data_vertex(update.ext_u), codec.get_data_vertex(update.ext_v))) {
                throw NativeResourceLimitException("Update would exceed max_edges");
            }
            return streaming_engine.execute_step(update, static_cast<uint32_t>(index));
        };

        const auto read_update = [&](size_t index, const char*& canonical_op, std::string& fault, bool& fault_present) {
            if (!legacy_json) {
                const auto& update = input.updates[index];
                canonical_op = update.op == UpdateOp::INSERT ? "+" : "-";
                fault_present = !opts.test_fault_tag.empty() && index == opts.test_fault_step;
                if (fault_present) fault = opts.test_fault_tag;
                return UpdateOperation{update.op, update.ext_u, update.ext_v, update.label};
            }

            const auto& update = (*legacy_updates)[index];
            if (!update.is_object() || !update.contains("op") || !update["op"].is_string()) {
                throw std::invalid_argument("Update 'op' must be a string");
            }
            const auto& op = update["op"].as_string();
            canonical_op = canonical_update_op(op);
            if (!canonical_op) {
                throw std::invalid_argument("Invalid update operation '" + op + "': must be '+', '-', 'INSERT', or 'DELETE'");
            }
            if (!update.contains("u") || !update["u"].is_int() || !update.contains("v") || !update["v"].is_int()) {
                throw std::invalid_argument("Update edge endpoints 'u' and 'v' must be integers");
            }
            auto operation = UpdateOperation{
                *canonical_op == '+' ? UpdateOp::INSERT : UpdateOp::DELETE,
                update["u"].as_int(), update["v"].as_int(), parse_typed_label(update["label"])
            };
            if (update.contains("fault")) {
                throw std::invalid_argument("Fault injection is unavailable in RapidFlow-APX");
            }
            fault_present = false;
            return operation;
        };

        if (if4) {
            // A requested DM-B that fell back on an orbit-metadata cap keeps the legacy anchor
            // search. IF-4 admits that run and reports the effective mode and fallback reason.
            const bool dm_b_cap_fallback = request_dm_b && dm_b_fallback != nullptr;
            if ((!streaming_engine.dm_b_active() && !dm_b_cap_fallback) || resources.effective_work ||
                continue_on_error || resources.effective_memory != RLIM_INFINITY) {
                throw NativeCliConflictException("IF4 requires active DM-B, no recovery and unlimited native work/address space");
            }

            const size_t limit = std::min(total_steps, static_cast<size_t>(
                opts.if4_step_limit.value_or(std::numeric_limits<uint32_t>::max())));
            std::vector<If4Step> steps;
            const auto prepare_start = ProfilingClock::now();
            json::Value observed;
            if (bound_if4) {
                const auto bytes = if4_binding::read_binding(opts.if4_binding_path);
                if (compute_sha256_hex(bytes) != opts.if4_binding_sha256)
                    throw NativeCliConflictException("IF4_BINDING_HASH_MISMATCH");
                const auto binding = parse_json_strict_unique(bytes, "IF4 case binding");
                const auto text_is = [&](const char* field, std::string_view value) {
                    return binding.contains(field) && binding[field].is_string() && binding[field].as_string() == value;
                };
                const auto int_is = [&](const char* field, uint64_t value) {
                    return binding.contains(field) && binding[field].is_int() &&
                           binding[field].as_int() >= 0 && static_cast<uint64_t>(binding[field].as_int()) == value;
                };
                if (!binding.is_object() || binding.obj.size() != 11 || !text_is("schema", "if4-case-binding-v1") ||
                    !text_is("case_id", opts.if4_case_id) || !int_is("k", k) || !int_is("updates", total_steps))
                    throw NativeCliConflictException("IF4_CASE_BINDING_MISMATCH");
                const std::string_view id = opts.if4_case_id;
                const auto dataset_end = id.find("__");
                const auto query_begin = dataset_end + 2;
                if (!text_is("dataset", id.substr(0, dataset_end)) ||
                    !text_is("query", id.substr(query_begin, id.find("__k", query_begin) - query_begin)) ||
                    !binding.contains("namespace") || !binding["namespace"].is_string() ||
                    binding["namespace"].as_string().empty())
                    throw NativeCliConflictException("IF4_CASE_IDENTITY_MISMATCH");

                std::vector<if4_binding::Vertex> vertices;
                std::vector<if4_binding::Edge> edges;
                std::string coordinates = "IF4C1";
                if4_binding::number(coordinates, canonical_order.size());
                for (const auto u : canonical_order) {
                    const auto id = codec.decode_query_vertex(u);
                    if4_binding::number(coordinates, id);
                    vertices.emplace_back(id, codec.decode_vertex_label(q_dense_vlabels.at(u)));
                }
                for (const auto& edge : q_dense_edges)
                    edges.emplace_back(codec.decode_query_vertex(edge.u), codec.decode_query_vertex(edge.v),
                                       codec.decode_edge_label(edge.label));
                const auto query_sha = compute_sha256_hex(if4_binding::graph_bytes(std::move(vertices), std::move(edges)));
                if (!text_is("query_sha256", query_sha))
                    throw NativeCliConflictException("IF4_QUERY_CONTENT_MISMATCH");
                if (!text_is("coordinates_sha256", compute_sha256_hex(coordinates)))
                    throw NativeCliConflictException("IF4_COORDINATE_MISMATCH");
                if (!text_is("graph_sha256", graph_identity))
                    throw NativeCliConflictException("IF4_GRAPH_CONTENT_MISMATCH");

                std::string stream_bytes = "IF4U1";
                if4_binding::number(stream_bytes, total_steps);
                for (size_t index = 0; index < total_steps; ++index) {
                    const char* op = nullptr;
                    std::string fault;
                    bool fault_present = false;
                    const auto update = read_update(index, op, fault, fault_present);
                    if (fault_present) throw NativeCliConflictException("IF4_BOUND_FAULT_UNSUPPORTED");
                    stream_bytes.push_back(*op);
                    if4_binding::number(stream_bytes, update.ext_u);
                    if4_binding::number(stream_bytes, update.ext_v);
                    if4_binding::label(stream_bytes, update.label);
                }
                if (!text_is("stream_sha256", compute_sha256_hex(stream_bytes)))
                    throw NativeCliConflictException("IF4_STREAM_CONTENT_MISMATCH");
                observed = binding;
                observed["binding_sha256"] = json::Value(opts.if4_binding_sha256);
                observed["digest_version"] = json::Value(std::string(if3::digest_version));
                observed["engine"] = json::Value(opts.if4_engine);
                // Mode is anchor/NLF as actually running; "+order-c-m5" marks the frontier selector.
                std::string mode = std::string("m2/") + (streaming_engine.dm_b_active() ? "dm-b" : "legacy") +
                    "/" + nlf_mode_name(streaming_engine.get_effective_nlf_mode()) + "/legacy";
                std::string reason = dm_b_fallback ? dm_b_fallback : "";
                const auto add_reason = [&](const std::string& value) {
                    reason += (reason.empty() ? "" : "+") + value;
                };
                if (!streaming_engine.get_fallback_reason().empty())
                    add_reason(streaming_engine.get_fallback_reason());
                if (opts.order_c) {
                    const bool active = streaming_engine.order_c_totals() != nullptr;
                    const bool memo = streaming_engine.order_c_memo() != nullptr;
                    if (active) mode += memo ? "+order-c-m5" : "+order-c";
                    else add_reason("ORDER_C_UNAVAILABLE");
                    if (active && opts.order_c_memo && !memo) add_reason("ORDER_C_MEMO_UNAVAILABLE");
                }
                observed["effective_mode"] = json::Value(mode);
                observed["fallback_reason"] = reason.empty() ? json::Value() : json::Value(reason);
                observed["resource_policy"] = json::Value("native-full-uncapped");
                observed["run_id"] = json::Value(opts.if4_run_id);
            }
            steps.reserve(limit);
            const auto prepare_ns = std::chrono::duration_cast<ProfilingNanoseconds>(
                ProfilingClock::now() - prepare_start).count();
            uint64_t stream_ns = 0;
            const char* status = limit == total_steps ? "PASS" : "STEP_LIMIT";
            std::string error;
            for (size_t index = 0; index < limit; ++index) {
                const char* op = nullptr;
                std::string fault;
                bool fault_present = false;
                ++attempted_steps;
                try {
                    const auto begin = ProfilingClock::now();
                    const auto update = read_update(index, op, fault, fault_present);
                    if (fault_present) apply_fault_hooks(fault);
                    const auto step = execute_update(update, index);
                    if (step.committed) ++committed_steps;
                    const auto elapsed = static_cast<uint64_t>(std::chrono::duration_cast<ProfilingNanoseconds>(
                        ProfilingClock::now() - begin).count());
                    if (step.status != StepStatus::SUCCESS) {
                        const auto failure = step_failure(step.status, step.error_message);
                        final_exit_code = failure.exit_code;
                        status = step.status == StepStatus::RESOURCE_EXHAUSTED ? "OOM" : "CRASH";
                        error = step.error_message;
                        break;
                    }
                    if (!step.committed || !step.digest || elapsed > INT64_MAX - stream_ns ||
                        fault == "REPORT_AFTER_COMMIT" || fault == "REPORT_RESULT_JSON" || fault == "REPORT_APPEND_STEP") {
                        fatal_delivery("IF4 cannot publish committed step");
                        return static_cast<int>(ExitCode::RESULT_DELIVERY_ERROR);
                    }
                    stream_ns += elapsed;
                    steps.push_back({*op, elapsed, *step.digest}); // Reserved; trivial record.
                } catch (const std::bad_alloc&) {
                    status = "OOM";
                    error = "std::bad_alloc";
                    final_exit_code = ExitCode::RESOURCE_LIMIT_ERROR;
                    break;
                } catch (const std::exception& ex) {
                    status = "CRASH";
                    error = ex.what();
                    final_exit_code = pre_execution_failure(ex).exit_code;
                    break;
                }
            }
            uint64_t with_entered = 0, with_exited = 0;
            for (const auto& step : steps) {
                with_entered += step.result.n_entered != 0;
                with_exited += step.result.n_exited != 0;
            }
            auto summary = json::Value::make_object();
            summary["type"] = json::Value("summary");
            summary["schema"] = json::Value("if4-v2");
            summary["run_id"] = json::Value(opts.if4_run_id);
            summary["case_id"] = json::Value(opts.if4_case_id);
            summary["engine"] = json::Value(opts.if4_engine);
            summary["status"] = json::Value(status);
            summary["error"] = json::Value(error);
            summary["steps_total"] = unsigned_json(total_steps);
            summary["steps_done"] = unsigned_json(steps.size());
            summary["t_load_ns"] = unsigned_json(macro_timing.input_parsing_ns);
            summary["t_init_ns"] = unsigned_json(macro_timing.initialization_wall_ns + prepare_ns);
            summary["t_stream_ns"] = unsigned_json(stream_ns);
            summary["peak_rss_bytes"] = json::Value(std::max<int64_t>(0, read_self_vmhwm_kib()) * 1024LL);
            summary["n_processes"] = json::Value(1);
            summary["steps_with_entered"] = unsigned_json(with_entered);
            summary["steps_with_exited"] = unsigned_json(with_exited);
            summary["limits"]["step_limit"] = opts.if4_step_limit ? unsigned_json(*opts.if4_step_limit) : json::Value();
            summary["limits"]["ram_limit_bytes"] = json::Value();
            summary["limits"]["time_limit_s"] = json::Value();
            try {
                write_if4(opts.output_path, steps, summary);
                if (bound_if4 && final_exit_code == ExitCode::SUCCESS && steps.size() == total_steps) {
                    auto receipt = json::serialize(observed, 0);
                    receipt.erase(std::remove(receipt.begin(), receipt.end(), '\n'), receipt.end());
                    std::cout << receipt << '\n';
                }
            } catch (const std::exception& ex) {
                fatal_delivery(ex.what());
                return static_cast<int>(ExitCode::RESULT_DELIVERY_ERROR);
            }
            return static_cast<int>(final_exit_code);
        }
        if (deep_diagnostics_enabled) {
            // Correctness mode: exact legacy per-step behavior with full graph_state and codec_state reconstruction
            notify_observer(observer, MeasurementStage::PRIMARY_TIMER_START, 0, observer_ctx);
            ProfilingTimePoint stream_t0 = ProfilingClock::now();

            for (size_t step_idx = 0; step_idx < total_steps; ++step_idx) {
                notify_observer(observer, MeasurementStage::STEP_EXECUTE_START, step_idx, observer_ctx);
                auto step_json = make_step_record(step_idx, "NOT_EXECUTED");
                const char* execution_status = nullptr;
                const char* delivery_stage = nullptr;
                bool committed = false;
                std::optional<DmBCounters> dm_b_step;
                DiagnosticCounter dm_b_launches;
                bool failed = false;
                ++attempted_steps;
                using FaultPoint = ApxTransactionManager::FaultPoint;
                std::string fault;
                try {
                    const char* canonical_op = nullptr;
                    bool fault_present = false;
                    auto upd = read_update(step_idx, canonical_op, fault, fault_present);
                    step_json["op"] = json::Value(canonical_op);
                    step_json["u"] = json::Value(upd.ext_u);
                    step_json["v"] = json::Value(upd.ext_v);
                    step_json["label"] = typed_label_to_json(upd.label);

                    apply_fault_hooks(fault);
                    StreamStepResult step_res = execute_update(upd, step_idx);
                    if (step_res.dm_b) {
                        dm_b_step = step_res.dm_b;
                        dm_b_launches = step_res.step_counters.anchors_started;
                    }
                    committed = step_res.committed;
                    if (committed) ++committed_steps;
                    execution_status = step_status_to_string(step_res.status);
                    failed = step_res.status != StepStatus::SUCCESS;
                    if (failed) {
                        auto failure = step_failure(step_res.status, step_res.error_message);
                        record_step_failure(step_idx, failure, step_res.error_message);
                        step_json["error_category"] = json::Value(failure.category);
                    }

                    delivery_stage = "AFTER_EXECUTION";
                    if (fault == "REPORT_AFTER_COMMIT") throw std::bad_alloc();
                    step_json["status"] = json::Value(execution_status);
                    step_json["error"] = json::Value(step_res.error_message);
                    step_json["commit_status"] = json::Value(committed ? "COMMITTED" : "NOT_COMMITTED");

                    delivery_stage = "RESULT_JSON";
                    if (fault == "REPORT_RESULT_JSON") throw std::bad_alloc();

                    json::Value step_cnt = json::Value::make_object();
                    populate_counters_json(step_cnt, step_res.step_counters, engine_type);
                    if (step_res.digest) step_json["if3"] = if3_digest_json(*step_res.digest);
                    if (step_res.dm_b) step_json["dm_b"] = dm_b_counters(
                        *step_res.dm_b, step_res.step_counters.anchors_started, profiling_enabled);
                    step_json["step_counters"] = step_cnt;

                    json::Value c_state = json::Value::make_object();
                    c_state["query_vertices_count"] = json::Value(codec.query_vertices_count());
                    c_state["data_vertices_count"] = json::Value(codec.data_vertices_count());
                    c_state["vertex_labels_count"] = json::Value(codec.vertex_labels_count());
                    c_state["edge_labels_count"] = json::Value(codec.edge_labels_count());
                    step_json["codec_state"] = c_state;

                    delivery_stage = "GRAPH_DIAGNOSTICS";
                    if (fault == "REPORT_GRAPH_DIAGNOSTICS") throw std::bad_alloc();
                    notify_observer(observer, MeasurementStage::CONSTRUCT_GRAPH_DIAGNOSTICS, step_idx, observer_ctx);
                    step_json["graph_state"] = build_graph_state_json(graph, codec);
                    if (profiling_enabled) {
                        json::Value p_step = json::Value::make_object();
                        p_step["step_total_ns"] = json::Value(static_cast<int64_t>(step_res.step_profiling.step_total_ns));
                        p_step["update_maintenance_ns"] = json::Value(static_cast<int64_t>(step_res.step_profiling.update_maintenance_ns));
                        p_step["search_ns"] = json::Value(static_cast<int64_t>(step_res.step_profiling.search_ns));
                        p_step["neighbor_retrieval_ns"] = json::Value(static_cast<int64_t>(step_res.step_profiling.neighbor_retrieval_ns));
                        p_step["search_core_ns"] = json::Value(static_cast<int64_t>(step_res.step_profiling.search_core_ns));
                        p_step["tuple_commit_ns"] = json::Value(static_cast<int64_t>(step_res.step_profiling.tuple_commit_ns));
                        p_step["tuple_sink_ns"] = json::Value(static_cast<int64_t>(step_res.step_profiling.tuple_sink_ns));
                        step_json["profiling"] = p_step;
                    }

                    delivery_stage = "APPEND_STEP";
                    if (fault == "REPORT_APPEND_STEP") throw std::bad_alloc();
                    serialized_steps.push_back(serialize_step_json_with_tuples(
                        std::move(step_json), step_res.entered_tuples, step_res.exited_tuples));
                    ++delivered_steps;
                } catch (const std::exception& e) {
                    failed = true;
                    if (execution_status) {
                        delivery_failed = true;
                        delivery_error = e.what();
                        remember_failure(step_idx, {"RESULT_DELIVERY_ERROR", ExitCode::RESULT_DELIVERY_ERROR}, delivery_error);
                        auto failure_record = make_step_record(step_idx, "DELIVERY_FAILED");
                        failure_record["commit_status"] = json::Value(committed ? "COMMITTED" : "NOT_COMMITTED");
                        failure_record["execution_status"] = json::Value(execution_status);
                        failure_record["delivery_status"] = json::Value("FAILED");
                        failure_record["delivery_stage"] = json::Value(delivery_stage ? delivery_stage : "RESULT_JSON");
                        failure_record["error"] = json::Value(delivery_error);
                        failure_record["error_category"] = json::Value("RESULT_DELIVERY_ERROR");
                        if (dm_b_step) failure_record["dm_b"] = dm_b_counters(*dm_b_step, dm_b_launches, profiling_enabled);
                        serialized_steps.push_back(json::serialize(failure_record, 0));
                    } else {
                        const auto failure = pre_execution_failure(e);
                        record_step_failure(step_idx, failure, e.what());
                        step_json["status"] = json::Value("ERROR");
                        step_json["error"] = json::Value(e.what());
                        step_json["error_category"] = json::Value(failure.category);
                        serialized_steps.push_back(json::serialize(step_json, 0));
                        ++delivered_steps;
                    }
                }
                if (failed) ++failed_steps;
                else ++completed_steps;
                notify_observer(observer, MeasurementStage::STEP_EXECUTE_END, step_idx, observer_ctx);

                const bool terminal_step = streaming_engine.get_tx_manager().is_session_poisoned()
                    || terminal_resource_step == step_idx;
                if (delivery_failed || (failed && !continue_on_error) || terminal_step) {
                    for (size_t rem = step_idx + 1; rem < total_steps; ++rem) {
                        serialized_steps.push_back(json::serialize(suffix_record(rem), 0));
                    }
                    break;
                }
            }

            ProfilingTimePoint stream_t1 = ProfilingClock::now();
            notify_observer(observer, MeasurementStage::PRIMARY_TIMER_STOP, total_steps, observer_ctx);
            run_profiling.streaming_exec_ns = std::chrono::duration_cast<ProfilingNanoseconds>(stream_t1 - stream_t0).count();
            macro_timing.streaming_loop_wall_ns = run_profiling.streaming_exec_ns;

            notify_observer(observer, MeasurementStage::REPORTING_START, 0, observer_ctx);
            ProfilingTimePoint report_t0 = ProfilingClock::now();

            json::Value exec_obj = json::Value::make_object();
            exec_obj["total_steps"] = json::Value(static_cast<int64_t>(total_steps));
            exec_obj["attempted_steps"] = json::Value(static_cast<int64_t>(attempted_steps));
            exec_obj["committed_steps"] = json::Value(static_cast<int64_t>(committed_steps));
            exec_obj["delivered_steps"] = json::Value(static_cast<int64_t>(delivered_steps));
            exec_obj["completed_steps"] = json::Value(static_cast<int64_t>(completed_steps));
            exec_obj["failed_steps"] = json::Value(static_cast<int64_t>(failed_steps));
            exec_obj["unattempted_steps"] = json::Value(static_cast<int64_t>(total_steps - attempted_steps));
            root_out["execution"] = exec_obj;

            const auto& counters = streaming_engine.get_cumulative_counters();
            json::Value cnt_json = json::Value::make_object();
            populate_counters_json(cnt_json, counters, engine_type);
            report_order_c();
            report_fcm();
            if (opts.static_frontier) {
                const auto& diagnostics = streaming_engine.frontier_diagnostics();
                root_out["frontier_order"]["selector_calls"] = counter_json(diagnostics.calls);
                root_out["frontier_order"]["selector_probes"] = counter_json(diagnostics.probes);
            }
            if (streaming_engine.dm_b_active()) root_out["dm_b"]["cumulative_counters"] = dm_b_counters(
                streaming_engine.dm_b_totals(), counters.anchors_started, profiling_enabled);
            cnt_json["raw_emissions"] = counter_json(sink.raw_emissions());
            cnt_json["unique_emissions"] = counter_json(sink.unique_emissions());
            cnt_json["committed_emissions"] = counter_json(sink.committed_emissions());
            cnt_json["discarded_emissions"] = counter_json(sink.discarded_emissions());
            root_out["counters"] = cnt_json;

            if (profiling_enabled) {
                json::Value p_root = json::Value::make_object();
                p_root["enabled"] = json::Value(true);
                p_root["profiling_schema_version"] = json::Value("1.2.0");
                p_root["input_parsing_ns"] = json::Value(static_cast<int64_t>(run_profiling.input_parsing_ns));
                p_root["graph_init_ns"] = json::Value(static_cast<int64_t>(run_profiling.graph_init_ns));
                p_root["query_prep_ns"] = json::Value(static_cast<int64_t>(run_profiling.query_prep_ns));
                p_root["streaming_loop_wall_ns"] = json::Value(static_cast<int64_t>(run_profiling.streaming_exec_ns));
                p_root["streaming_exec_ns"] = json::Value(static_cast<int64_t>(run_profiling.streaming_exec_ns));

                const auto& cp = streaming_engine.get_cumulative_profiling();
                p_root["native_step_total_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_step_total_ns));

                json::Value p_cum = json::Value::make_object();
                p_cum["step_total_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_step_total_ns));
                p_cum["update_maintenance_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_update_maintenance_ns));
                p_cum["search_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_search_ns));
                p_cum["neighbor_retrieval_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_neighbor_retrieval_ns));
                p_cum["search_core_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_search_core_ns));
                p_cum["tuple_commit_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_tuple_sink_ns));
                p_cum["tuple_sink_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_tuple_sink_ns));
                p_root["cumulative"] = p_cum;

                p_root["cumulative_step_total_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_step_total_ns));
                p_root["cumulative_update_maintenance_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_update_maintenance_ns));
                p_root["cumulative_search_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_search_ns));
                p_root["cumulative_neighbor_retrieval_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_neighbor_retrieval_ns));
                p_root["cumulative_search_core_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_search_core_ns));
                p_root["cumulative_tuple_commit_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_tuple_sink_ns));
                p_root["cumulative_tuple_sink_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_tuple_sink_ns));
                auto cur_t = ProfilingClock::now();
                int64_t pre_output_ns = static_cast<int64_t>(std::chrono::duration_cast<ProfilingNanoseconds>(cur_t - run_wall_t0).count());
                p_root["pre_output_wall_ns"] = json::Value(pre_output_ns);
                p_root["total_wall_ns"] = json::Value(pre_output_ns);
                root_out["profiling"] = p_root;
            }

            if (first_failing_step != total_steps) {
                root_out["first_failing_step_index"] = json::Value(first_failing_step);
                root_out["first_failure_category"] = json::Value(first_failing_category);
                root_out["first_failure_message"] = json::Value(first_failing_error);
                root_out["status"] = json::Value("FAIL");
                root_out["error_category"] = json::Value(first_failing_category);
                root_out["error_message"] = json::Value(first_failing_error);
                final_exit_code = first_failing_exit;
                if (delivery_failed) {
                    root_out["error_category"] = json::Value("RESULT_DELIVERY_ERROR");
                    root_out["error_message"] = json::Value(delivery_error);
                    final_exit_code = ExitCode::RESULT_DELIVERY_ERROR;
                }
            } else {
                root_out["status"] = json::Value("SUCCESS");
                root_out["error_category"] = json::Value("NONE");
                final_exit_code = ExitCode::SUCCESS;
            }

            report_terminal_resource();
            ProfilingTimePoint report_t1 = ProfilingClock::now();
            macro_timing.reporting_wall_ns = std::chrono::duration_cast<ProfilingNanoseconds>(report_t1 - report_t0).count();
            notify_observer(observer, MeasurementStage::REPORTING_END, 0, observer_ctx);
        } else {
            // PERFORMANCE (PROFILE_OFF) or DIAGNOSTIC (PROFILE_ON) mode:
            // Exclude deep graph/codec diagnostics and per-step JSON DOM construction from the timed loop.
            std::vector<RetainedStepOutcome> retained_steps;
            retained_steps.reserve(total_steps);

            notify_observer(observer, MeasurementStage::PRIMARY_TIMER_START, 0, observer_ctx);
            ProfilingTimePoint stream_t0 = ProfilingClock::now();

            for (size_t step_idx = 0; step_idx < total_steps; ++step_idx) {
                notify_observer(observer, MeasurementStage::STEP_EXECUTE_START, step_idx, observer_ctx);
                RetainedStepOutcome outcome;
                outcome.step_index = step_idx;
                bool failed = false;
                bool stop_for_delivery_fault = false;
                ++attempted_steps;

                try {
                    bool fault_present = false;
                    const char* canonical_op = nullptr;
                    auto upd = [&] {
                        try {
                            return read_update(step_idx, canonical_op, outcome.fault_tag, fault_present);
                        } catch (...) {
                            outcome.has_op = canonical_op != nullptr;
                            outcome.canonical_op = canonical_op;
                            throw;
                        }
                    }();
                    outcome.has_op = true;
                    outcome.canonical_op = canonical_op;
                    outcome.ext_u = upd.ext_u;
                    outcome.ext_v = upd.ext_v;
                    outcome.has_label = true;
                    outcome.label = upd.label;

                    if (fault_present || !opts.test_fault_tag.empty()) {
                        apply_fault_hooks(outcome.fault_tag);
                    }

                    outcome.step_res = execute_update(upd, step_idx);
                    outcome.has_step_res = true;

                    if (outcome.step_res.committed) {
                        ++committed_steps;
                    }
                    failed = (outcome.step_res.status != StepStatus::SUCCESS);
                    if (failed) {
                        auto failure = step_failure(outcome.step_res.status, outcome.step_res.error_message);
                        record_step_failure(step_idx, failure, outcome.step_res.error_message);
                    }
                    // Post-commit reporting faults tested outside graph diagnostics still abort step delivery
                    if (outcome.fault_tag == "REPORT_AFTER_COMMIT" || outcome.fault_tag == "REPORT_RESULT_JSON" || outcome.fault_tag == "REPORT_APPEND_STEP") {
                        failed = true;
                        stop_for_delivery_fault = true;
                    }
                } catch (const std::exception& e) {
                    failed = true;
                    outcome.pre_exec_error = true;
                    outcome.pre_exec_failure = pre_execution_failure(e);
                    outcome.pre_exec_message = e.what();
                    record_step_failure(step_idx, outcome.pre_exec_failure, e.what());
                }

                if (failed) ++failed_steps;
                else ++completed_steps;

                retained_steps.push_back(std::move(outcome));
                notify_observer(observer, MeasurementStage::STEP_EXECUTE_END, step_idx, observer_ctx);

                const bool terminal_step = streaming_engine.get_tx_manager().is_session_poisoned()
                    || terminal_resource_step == step_idx;
                if (stop_for_delivery_fault || (failed && !continue_on_error) || terminal_step) {
                    break;
                }
            }

            ProfilingTimePoint stream_t1 = ProfilingClock::now();
            notify_observer(observer, MeasurementStage::PRIMARY_TIMER_STOP, total_steps, observer_ctx);
            run_profiling.streaming_exec_ns = std::chrono::duration_cast<ProfilingNanoseconds>(stream_t1 - stream_t0).count();
            macro_timing.streaming_loop_wall_ns = run_profiling.streaming_exec_ns;

            // Deferred Output Construction & Serialization DOM Assembly (strictly AFTER timer stop)
            notify_observer(observer, MeasurementStage::REPORTING_START, 0, observer_ctx);
            ProfilingTimePoint report_t0 = ProfilingClock::now();

            for (auto& rstep : retained_steps) {
                const size_t s_idx = rstep.step_index;
                if (rstep.pre_exec_error) {
                    auto step_json = make_step_record(s_idx, "ERROR");
                    if (rstep.has_op) step_json["op"] = json::Value(rstep.canonical_op);
                    step_json["u"] = json::Value(rstep.ext_u);
                    step_json["v"] = json::Value(rstep.ext_v);
                    if (rstep.has_label) step_json["label"] = typed_label_to_json(rstep.label);
                    step_json["error"] = json::Value(rstep.pre_exec_message);
                    step_json["error_category"] = json::Value(rstep.pre_exec_failure.category);
                    serialized_steps.push_back(json::serialize(step_json, 0));
                    ++delivered_steps;
                    continue;
                }

                const char* execution_status = step_status_to_string(rstep.step_res.status);
                const char* delivery_stage = nullptr;
                auto step_json = make_step_record(s_idx, "NOT_EXECUTED");
                try {
                    step_json["op"] = json::Value(rstep.canonical_op);
                    step_json["u"] = json::Value(rstep.ext_u);
                    step_json["v"] = json::Value(rstep.ext_v);
                    step_json["label"] = typed_label_to_json(rstep.label);

                    delivery_stage = "AFTER_EXECUTION";
                    if (rstep.fault_tag == "REPORT_AFTER_COMMIT") throw std::bad_alloc();

                    step_json["status"] = json::Value(execution_status);
                    step_json["error"] = json::Value(rstep.step_res.error_message);
                    step_json["commit_status"] = json::Value(rstep.step_res.committed ? "COMMITTED" : "NOT_COMMITTED");
                    if (rstep.step_res.status != StepStatus::SUCCESS) {
                        auto failure = step_failure(rstep.step_res.status, rstep.step_res.error_message);
                        step_json["error_category"] = json::Value(failure.category);
                    }

                    delivery_stage = "RESULT_JSON";
                    if (rstep.fault_tag == "REPORT_RESULT_JSON") throw std::bad_alloc();

                    json::Value step_cnt = json::Value::make_object();
                    populate_counters_json(step_cnt, rstep.step_res.step_counters, engine_type);
                    if (rstep.step_res.digest) step_json["if3"] = if3_digest_json(*rstep.step_res.digest);
                    if (rstep.step_res.dm_b) step_json["dm_b"] = dm_b_counters(
                        *rstep.step_res.dm_b, rstep.step_res.step_counters.anchors_started, profiling_enabled);
                    step_json["step_counters"] = std::move(step_cnt);

                    if (profiling_enabled) {
                        json::Value p_step = json::Value::make_object();
                        p_step["step_total_ns"] = json::Value(static_cast<int64_t>(rstep.step_res.step_profiling.step_total_ns));
                        p_step["update_maintenance_ns"] = json::Value(static_cast<int64_t>(rstep.step_res.step_profiling.update_maintenance_ns));
                        p_step["search_ns"] = json::Value(static_cast<int64_t>(rstep.step_res.step_profiling.search_ns));
                        p_step["neighbor_retrieval_ns"] = json::Value(static_cast<int64_t>(rstep.step_res.step_profiling.neighbor_retrieval_ns));
                        p_step["search_core_ns"] = json::Value(static_cast<int64_t>(rstep.step_res.step_profiling.search_core_ns));
                        p_step["tuple_commit_ns"] = json::Value(static_cast<int64_t>(rstep.step_res.step_profiling.tuple_commit_ns));
                        p_step["tuple_sink_ns"] = json::Value(static_cast<int64_t>(rstep.step_res.step_profiling.tuple_sink_ns));
                        step_json["profiling"] = std::move(p_step);
                    }

                    delivery_stage = "APPEND_STEP";
                    if (rstep.fault_tag == "REPORT_APPEND_STEP") throw std::bad_alloc();
                    serialized_steps.push_back(serialize_step_json_with_tuples(
                        std::move(step_json), rstep.step_res.entered_tuples, rstep.step_res.exited_tuples));
                    std::vector<std::vector<int64_t>>().swap(rstep.step_res.entered_tuples);
                    std::vector<std::vector<int64_t>>().swap(rstep.step_res.exited_tuples);
                    ++delivered_steps;
                } catch (const std::exception& e) {
                    delivery_failed = true;
                    delivery_error = e.what();
                    remember_failure(s_idx, {"RESULT_DELIVERY_ERROR", ExitCode::RESULT_DELIVERY_ERROR}, delivery_error);
                    auto failure_record = make_step_record(s_idx, "DELIVERY_FAILED");
                    failure_record["commit_status"] = json::Value(rstep.step_res.committed ? "COMMITTED" : "NOT_COMMITTED");
                    failure_record["execution_status"] = json::Value(execution_status);
                    failure_record["delivery_status"] = json::Value("FAILED");
                    failure_record["delivery_stage"] = json::Value(delivery_stage ? delivery_stage : "RESULT_JSON");
                    failure_record["error"] = json::Value(delivery_error);
                    failure_record["error_category"] = json::Value("RESULT_DELIVERY_ERROR");
                    if (rstep.has_step_res && rstep.step_res.dm_b) failure_record["dm_b"] = dm_b_counters(
                        *rstep.step_res.dm_b, rstep.step_res.step_counters.anchors_started, profiling_enabled);
                    serialized_steps.push_back(json::serialize(failure_record, 0));
                }
            }

            for (size_t rem = retained_steps.size(); rem < total_steps; ++rem) {
                serialized_steps.push_back(json::serialize(suffix_record(rem), 0));
            }

            json::Value exec_obj = json::Value::make_object();
            exec_obj["total_steps"] = json::Value(static_cast<int64_t>(total_steps));
            exec_obj["attempted_steps"] = json::Value(static_cast<int64_t>(attempted_steps));
            exec_obj["committed_steps"] = json::Value(static_cast<int64_t>(committed_steps));
            exec_obj["delivered_steps"] = json::Value(static_cast<int64_t>(delivered_steps));
            exec_obj["completed_steps"] = json::Value(static_cast<int64_t>(completed_steps));
            exec_obj["failed_steps"] = json::Value(static_cast<int64_t>(failed_steps));
            exec_obj["unattempted_steps"] = json::Value(static_cast<int64_t>(total_steps - attempted_steps));
            root_out["execution"] = exec_obj;

            const auto& counters = streaming_engine.get_cumulative_counters();
            json::Value cnt_json = json::Value::make_object();
            populate_counters_json(cnt_json, counters, engine_type);
            report_order_c();
            report_fcm();
            if (opts.static_frontier) {
                const auto& diagnostics = streaming_engine.frontier_diagnostics();
                root_out["frontier_order"]["selector_calls"] = counter_json(diagnostics.calls);
                root_out["frontier_order"]["selector_probes"] = counter_json(diagnostics.probes);
            }
            if (streaming_engine.dm_b_active()) root_out["dm_b"]["cumulative_counters"] = dm_b_counters(
                streaming_engine.dm_b_totals(), counters.anchors_started, profiling_enabled);
            cnt_json["raw_emissions"] = counter_json(sink.raw_emissions());
            cnt_json["unique_emissions"] = counter_json(sink.unique_emissions());
            cnt_json["committed_emissions"] = counter_json(sink.committed_emissions());
            cnt_json["discarded_emissions"] = counter_json(sink.discarded_emissions());
            root_out["counters"] = cnt_json;

            if (profiling_enabled) {
                json::Value p_root = json::Value::make_object();
                p_root["enabled"] = json::Value(true);
                p_root["profiling_schema_version"] = json::Value("1.2.0");
                p_root["input_parsing_ns"] = json::Value(static_cast<int64_t>(run_profiling.input_parsing_ns));
                p_root["graph_init_ns"] = json::Value(static_cast<int64_t>(run_profiling.graph_init_ns));
                p_root["query_prep_ns"] = json::Value(static_cast<int64_t>(run_profiling.query_prep_ns));
                p_root["streaming_loop_wall_ns"] = json::Value(static_cast<int64_t>(run_profiling.streaming_exec_ns));
                p_root["streaming_exec_ns"] = json::Value(static_cast<int64_t>(run_profiling.streaming_exec_ns));

                const auto& cp = streaming_engine.get_cumulative_profiling();
                p_root["native_step_total_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_step_total_ns));

                json::Value p_cum = json::Value::make_object();
                p_cum["step_total_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_step_total_ns));
                p_cum["update_maintenance_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_update_maintenance_ns));
                p_cum["search_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_search_ns));
                p_cum["neighbor_retrieval_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_neighbor_retrieval_ns));
                p_cum["search_core_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_search_core_ns));
                p_cum["tuple_commit_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_tuple_sink_ns));
                p_cum["tuple_sink_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_tuple_sink_ns));
                p_root["cumulative"] = p_cum;

                p_root["cumulative_step_total_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_step_total_ns));
                p_root["cumulative_update_maintenance_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_update_maintenance_ns));
                p_root["cumulative_search_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_search_ns));
                p_root["cumulative_neighbor_retrieval_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_neighbor_retrieval_ns));
                p_root["cumulative_search_core_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_search_core_ns));
                p_root["cumulative_tuple_commit_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_tuple_sink_ns));
                p_root["cumulative_tuple_sink_ns"] = json::Value(static_cast<int64_t>(cp.cumulative_tuple_sink_ns));
                auto cur_t = ProfilingClock::now();
                int64_t pre_output_ns = static_cast<int64_t>(std::chrono::duration_cast<ProfilingNanoseconds>(cur_t - run_wall_t0).count());
                p_root["pre_output_wall_ns"] = json::Value(pre_output_ns);
                p_root["total_wall_ns"] = json::Value(pre_output_ns);
                root_out["profiling"] = p_root;
            }

            if (first_failing_step != total_steps) {
                root_out["first_failing_step_index"] = json::Value(first_failing_step);
                root_out["first_failure_category"] = json::Value(first_failing_category);
                root_out["first_failure_message"] = json::Value(first_failing_error);
                root_out["status"] = json::Value("FAIL");
                root_out["error_category"] = json::Value(first_failing_category);
                root_out["error_message"] = json::Value(first_failing_error);
                final_exit_code = first_failing_exit;
                if (delivery_failed) {
                    root_out["error_category"] = json::Value("RESULT_DELIVERY_ERROR");
                    root_out["error_message"] = json::Value(delivery_error);
                    final_exit_code = ExitCode::RESULT_DELIVERY_ERROR;
                }
            } else {
                root_out["status"] = json::Value("SUCCESS");
                root_out["error_category"] = json::Value("NONE");
                final_exit_code = ExitCode::SUCCESS;
            }

            report_terminal_resource();
            ProfilingTimePoint report_t1 = ProfilingClock::now();
            macro_timing.reporting_wall_ns = std::chrono::duration_cast<ProfilingNanoseconds>(report_t1 - report_t0).count();
            notify_observer(observer, MeasurementStage::REPORTING_END, 0, observer_ctx);
        }
    } catch (const FcmInitIntegrityFailure&) {
        root_out["failure_phase"] = json::Value("ENGINE_INIT");
        root_out["error_category"] = json::Value("INVARIANT_VIOLATION");
        root_out["error_message"] = json::Value("FCM preparation failed integrity validation");
        final_exit_code = ExitCode::STEP_FAILURE;
    } catch (const OrderCInitIntegrityFailure&) {
        root_out["failure_phase"] = json::Value("ENGINE_INIT");
        root_out["error_category"] = json::Value("INVARIANT_VIOLATION");
        root_out["error_message"] = json::Value("ORDER-C preparation failed integrity validation");
        final_exit_code = ExitCode::STEP_FAILURE;
    } catch (const FrontierInitIntegrityFailure&) {
        root_out["failure_phase"] = json::Value("ENGINE_INIT");
        root_out["error_category"] = json::Value("INVARIANT_VIOLATION");
        root_out["error_message"] = json::Value("Static frontier metadata failed integrity validation");
        final_exit_code = ExitCode::STEP_FAILURE;
    } catch (const DmBInitIntegrityFailure&) {
        root_out["status"] = json::Value("FAIL");
        root_out["failure_phase"] = json::Value("ENGINE_INIT");
        root_out["error_category"] = json::Value("INVARIANT_VIOLATION");
        root_out["error_message"] = json::Value("DM-B metadata failed integrity validation");
        final_exit_code = ExitCode::STEP_FAILURE;
    } catch (const NativeResourceLimitException& e) {
        root_out["error_category"] = json::Value("RESOURCE_LIMIT_ERROR");
        root_out["error_message"] = json::Value(e.what());
        final_exit_code = ExitCode::RESOURCE_LIMIT_ERROR;
    } catch (const NativeIoException& e) {
        root_out["error_category"] = json::Value("IO_ERROR");
        root_out["error_message"] = json::Value(e.what());
        final_exit_code = ExitCode::IO_ERROR;
    } catch (const NativeCliConflictException& e) {
        std::cerr << "Error: " << e.what() << "\n";
        return static_cast<int>(ExitCode::CLI_ARG_ERROR);
    } catch (const InvalidThresholdException& e) {
        root_out["status"] = json::Value("FAIL");
        root_out["error_category"] = json::Value("DOMAIN_ERROR");
        root_out["error_message"] = json::Value(e.what());
        final_exit_code = ExitCode::DOMAIN_REJECTION;
    } catch (const InvalidQueryException& e) {
        root_out["status"] = json::Value("FAIL");
        root_out["error_category"] = json::Value("DOMAIN_ERROR");
        root_out["error_message"] = json::Value(e.what());
        final_exit_code = ExitCode::DOMAIN_REJECTION;
    } catch (const WorkBudgetExceededException& e) {
        root_out["status"] = json::Value("FAIL");
        root_out["error_category"] = json::Value("WORK_BUDGET_EXCEEDED");
        root_out["error_message"] = json::Value(e.what());
        final_exit_code = ExitCode::WORK_BUDGET_EXCEEDED;
    } catch (const std::invalid_argument& e) {
        root_out["status"] = json::Value("FAIL");
        root_out["error_category"] = json::Value("INPUT_SCHEMA_ERROR");
        root_out["error_message"] = json::Value(e.what());
        final_exit_code = ExitCode::INPUT_PARSE_ERROR;
    } catch (const std::bad_alloc&) {
        if (attempted_steps != 0) {
            fatal_delivery("std::bad_alloc");
            return static_cast<int>(ExitCode::RESULT_DELIVERY_ERROR);
        }
        root_out["status"] = json::Value("FAIL");
        root_out["error_category"] = json::Value("RESOURCE_LIMIT_ERROR");
        root_out["error_message"] = json::Value("std::bad_alloc");
        final_exit_code = ExitCode::RESOURCE_LIMIT_ERROR;
    } catch (const std::exception& e) {
        if (attempted_steps != 0) {
            fatal_delivery(e.what());
            return static_cast<int>(ExitCode::RESULT_DELIVERY_ERROR);
        }
        root_out["status"] = json::Value("FAIL");
        root_out["error_category"] = json::Value("UNCAUGHT_ERROR");
        root_out["error_message"] = json::Value(e.what());
        final_exit_code = ExitCode::UNCAUGHT_ERROR;
    }

    if (!legacy_json && final_exit_code != ExitCode::SUCCESS) {
        root_out["failure_phase"] = json::Value(input_phase);
        std::cerr << root_out["error_category"].as_string() << ": " << root_out["error_message"].as_string() << "\n";
    }

    if (if4) {
        std::cerr << "IF4 preparation failed: " << root_out["error_message"].as_string() << '\n';
        return static_cast<int>(final_exit_code);
    }
    if (opts.explicit_execution_purpose) {
        attach_measurement_metadata(
            root_out, opts.execution_purpose, profiling_enabled, deep_diagnostics_enabled, macro_timing
        );
    }

    try {
        std::string err_msg;
        NativeReportFile native_result;
        const auto result_path = legacy_json ? opts.output_path : native_result.create(opts.output_path);
        if (!write_root_with_steps_streamed(result_path, root_out, serialized_steps, err_msg)) {
            std::fprintf(stderr, "Output write failure: ");
            fatal_delivery(err_msg.c_str());
            return static_cast<int>(ExitCode::IO_ERROR);
        }
        if (!opts.profile_output_path.empty() && profiling_enabled && root_out.contains("profiling")) {
            NativeReportFile native_profile;
            const auto profile_path = legacy_json ? opts.profile_output_path : native_profile.create(opts.profile_output_path);
            if (!write_json_file_safe(profile_path, json::serialize(root_out["profiling"], 2), err_msg)) {
                std::fprintf(stderr, "Profile output write failure: ");
                fatal_delivery(err_msg.c_str());
                return static_cast<int>(ExitCode::IO_ERROR);
            }
        }
    } catch (const NativeIoException& e) {
        fatal_delivery(e.what());
        return static_cast<int>(ExitCode::IO_ERROR);
    } catch (const std::exception& e) {
        fatal_delivery(e.what());
        return static_cast<int>(ExitCode::RESULT_DELIVERY_ERROR);
    }

    return static_cast<int>(final_exit_code);
}

} // namespace rapidflow_apx
