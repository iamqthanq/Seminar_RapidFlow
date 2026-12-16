#include "native_input.h"

#include <algorithm>
#include <cctype>
#include <cerrno>
#include <charconv>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <filesystem>
#include <iomanip>
#include <limits>
#include <optional>
#include <sstream>
#include <sys/stat.h>
#include <unistd.h>
#include <unordered_map>
#include <unordered_set>

#include <openssl/sha.h>

#include "rapidflow_apx/authoritative_graph.h"

namespace fs = std::filesystem;

namespace rapidflow_apx {

namespace {

constexpr uint32_t MAX_NATIVE_CODE = std::numeric_limits<uint32_t>::max() - 2; // UINT32_MAX - 2

std::string sha256_final_hex(SHA256_CTX& ctx) {
    unsigned char hash[SHA256_DIGEST_LENGTH];
    SHA256_Final(hash, &ctx);
    std::ostringstream oss;
    for (int i = 0; i < SHA256_DIGEST_LENGTH; ++i) {
        oss << std::hex << std::setw(2) << std::setfill('0') << static_cast<int>(hash[i]);
    }
    return oss.str();
}

bool is_lower_hex64(const std::string& s) noexcept {
    if (s.size() != 64) return false;
    for (char c : s) {
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
    }
    return true;
}

std::string normalize_path_lexical(const std::string& p) {
    if (p.empty()) return {};
    std::error_code ec;
    fs::path abs_p = fs::weakly_canonical(fs::path(p), ec);
    if (!ec) return abs_p.string();
    return fs::path(p).lexically_normal().string();
}

void check_no_output_alias(
    const std::string& input_path,
    dev_t in_dev,
    ino_t in_ino,
    bool has_in_stat,
    const HarnessOptions& opts
) {
    const std::string norm_in = normalize_path_lexical(input_path);
    auto check_target = [&](const std::string& out_path, const char* flag_name) {
        if (out_path.empty()) return;
        if (out_path == input_path || (!norm_in.empty() && norm_in == normalize_path_lexical(out_path))) {
            throw NativeCliConflictException(std::string("Refusing output aliasing: ") + flag_name + " targets input file " + input_path);
        }
        if (has_in_stat) {
            struct stat st_out {};
            if (::lstat(out_path.c_str(), &st_out) == 0 && st_out.st_dev == in_dev && st_out.st_ino == in_ino) {
                throw NativeCliConflictException(std::string("Refusing output inode aliasing: ") + flag_name + " targets input file " + input_path);
            }
        }
    };
    check_target(opts.output_path, "--output");
    check_target(opts.profile_output_path, "--profile-output");
}

struct ScopedFd {
    int fd{-1};
    ~ScopedFd() {
        if (fd >= 0) {
            ::close(fd);
        }
    }
    ScopedFd() = default;
    ScopedFd(const ScopedFd&) = delete;
    ScopedFd& operator=(const ScopedFd&) = delete;
};

// Opens a file with O_RDONLY | O_NONBLOCK, verifies S_ISREG, checks size cap and output aliasing.
void open_pinned_regular_file(
    const std::string& path,
    uint64_t max_bytes,
    const HarnessOptions& opts,
    ScopedFd& out_fd,
    uint64_t& out_size
) {
    if (path.empty()) {
        throw std::invalid_argument("Empty file path");
    }
    out_fd.fd = ::open(path.c_str(), O_RDONLY | O_NONBLOCK);
    if (out_fd.fd < 0) {
        throw NativeIoException("Cannot open file '" + path + "': " + std::strerror(errno));
    }
    struct stat st {};
    if (::fstat(out_fd.fd, &st) != 0) {
        throw NativeIoException("Cannot stat file '" + path + "': " + std::strerror(errno));
    }
    if (!S_ISREG(st.st_mode)) {
        throw std::invalid_argument("Input path is not a regular file: " + path);
    }
    if (st.st_size < 0) {
        throw NativeIoException("Invalid file size on: " + path);
    }
    out_size = static_cast<uint64_t>(st.st_size);
    check_no_output_alias(path, st.st_dev, st.st_ino, true, opts);
    if (out_size > max_bytes) {
        throw NativeResourceLimitException(
            "File '" + path + "' size (" + std::to_string(out_size) +
            " bytes) exceeds limit (" + std::to_string(max_bytes) + " bytes)"
        );
    }
}

void read_regular_file_bytes_and_sha256(
    const std::string& path,
    uint64_t max_bytes,
    const HarnessOptions& opts,
    std::string& out_bytes,
    std::string& out_sha256,
    uint64_t& out_size
) {
    ScopedFd sfd;
    open_pinned_regular_file(path, max_bytes, opts, sfd, out_size);
    out_bytes.clear();
    out_bytes.reserve(static_cast<size_t>(out_size));

    SHA256_CTX ctx;
    SHA256_Init(&ctx);
    char buf[65536];
    uint64_t total_read = 0;
    while (true) {
        ssize_t n = ::read(sfd.fd, buf, sizeof(buf));
        if (n < 0) {
            if (errno == EINTR) continue;
            throw NativeIoException("Read error on '" + path + "': " + std::strerror(errno));
        }
        if (n == 0) break;
        const size_t chunk = static_cast<size_t>(n);
        if (chunk > max_bytes - total_read) {
            throw NativeResourceLimitException("File exceeds byte limit while reading: " + path);
        }
        total_read += chunk;
        SHA256_Update(&ctx, buf, chunk);
        out_bytes.append(buf, chunk);
    }
    out_size = total_read;
    out_sha256 = sha256_final_hex(ctx);
}

template <typename LineFn>
void stream_regular_file_lines_hashed(
    const std::string& path,
    uint64_t max_bytes,
    uint64_t max_line_bytes,
    const HarnessOptions& opts,
    std::string& out_sha256,
    uint64_t& out_size,
    LineFn&& on_line
) {
    ScopedFd sfd;
    open_pinned_regular_file(path, max_bytes, opts, sfd, out_size);

    SHA256_CTX ctx;
    SHA256_Init(&ctx);
    char buf[65536];
    std::string line;
    uint64_t total_read = 0;
    size_t lineno = 0;
    bool checked_bom = false;

    auto emit_line = [&]() {
        ++lineno;
        if (lineno == 1 && !checked_bom) {
            checked_bom = true;
            if (line.size() >= 3 &&
                static_cast<unsigned char>(line[0]) == 0xEF &&
                static_cast<unsigned char>(line[1]) == 0xBB &&
                static_cast<unsigned char>(line[2]) == 0xBF) {
                line.erase(0, 3);
            }
        }
        if (!line.empty() && line.back() == '\r') {
            line.pop_back();
        }
        on_line(lineno, line);
        line.clear();
    };

    while (true) {
        ssize_t n = ::read(sfd.fd, buf, sizeof(buf));
        if (n < 0) {
            if (errno == EINTR) continue;
            throw NativeIoException("Read error on '" + path + "': " + std::strerror(errno));
        }
        if (n == 0) break;
        const size_t chunk = static_cast<size_t>(n);
        if (chunk > max_bytes - total_read) {
            throw NativeResourceLimitException("File exceeds byte limit while reading: " + path);
        }
        total_read += chunk;
        SHA256_Update(&ctx, buf, chunk);

        size_t start = 0;
        for (size_t i = 0; i < chunk; ++i) {
            if (buf[i] == '\0') {
                throw std::invalid_argument(path + ": NUL byte is forbidden in text graph/stream file");
            }
            if (buf[i] == '\n') {
                const size_t seg_len = i - start;
                if (seg_len > max_line_bytes - line.size()) {
                    throw NativeResourceLimitException(path + ": line exceeds max_line_bytes limit");
                }
                line.append(buf + start, seg_len);
                emit_line();
                start = i + 1;
            }
        }
        if (start < chunk) {
            const size_t seg_len = chunk - start;
            if (seg_len > max_line_bytes - line.size()) {
                throw NativeResourceLimitException(path + ": line exceeds max_line_bytes limit");
            }
            line.append(buf + start, seg_len);
        }
    }
    if (!line.empty()) {
        emit_line();
    }
    out_size = total_read;
    out_sha256 = sha256_final_hex(ctx);
}

// --- Strict Duplicate-Key JSON Parser (for RF40 manifest.json / codec.json ONLY) ---

class StrictJsonParser {
public:
    explicit StrictJsonParser(const std::string& src, const std::string& context)
        : s_(src), ctx_(context) {}

    json::Value parse_root() {
        skip_bom_if_present();
        skip_ws();
        json::Value root = parse_value(0);
        skip_ws();
        if (pos_ != s_.size()) {
            throw std::invalid_argument(ctx_ + ": trailing data after JSON root value");
        }
        return root;
    }

private:
    static constexpr int MAX_DEPTH = 64;
    const std::string& s_;
    const std::string& ctx_;
    size_t pos_{0};

    void skip_bom_if_present() {
        if (s_.size() >= 3 &&
            static_cast<unsigned char>(s_[0]) == 0xEF &&
            static_cast<unsigned char>(s_[1]) == 0xBB &&
            static_cast<unsigned char>(s_[2]) == 0xBF) {
            pos_ = 3;
        }
    }

    void skip_ws() {
        while (pos_ < s_.size() && (s_[pos_] == ' ' || s_[pos_] == '\t' || s_[pos_] == '\n' || s_[pos_] == '\r')) {
            ++pos_;
        }
    }

    uint32_t read_hex_quad() {
        if (s_.size() - pos_ < 4) {
            throw std::invalid_argument(ctx_ + ": incomplete Unicode escape");
        }
        uint32_t value = 0;
        for (int i = 0; i < 4; ++i) {
            const char digit = s_[pos_++];
            value <<= 4;
            if (digit >= '0' && digit <= '9') value += static_cast<uint32_t>(digit - '0');
            else if (digit >= 'a' && digit <= 'f') value += static_cast<uint32_t>(digit - 'a' + 10);
            else if (digit >= 'A' && digit <= 'F') value += static_cast<uint32_t>(digit - 'A' + 10);
            else throw std::invalid_argument(ctx_ + ": invalid Unicode hex digit");
        }
        return value;
    }

    static void append_utf8(std::string& out, uint32_t scalar) {
        if (scalar < 0x80) {
            out += static_cast<char>(scalar);
            return;
        }
        if (scalar >= 0x10000) {
            out += static_cast<char>(0xF0 | (scalar >> 18));
            out += static_cast<char>(0x80 | ((scalar >> 12) & 0x3F));
        } else if (scalar >= 0x800) {
            out += static_cast<char>(0xE0 | (scalar >> 12));
        } else {
            out += static_cast<char>(0xC0 | (scalar >> 6));
        }
        if (scalar >= 0x800) out += static_cast<char>(0x80 | ((scalar >> 6) & 0x3F));
        out += static_cast<char>(0x80 | (scalar & 0x3F));
    }

    uint32_t read_unicode_escape() {
        const uint32_t first = read_hex_quad();
        if (first < 0xD800 || first > 0xDFFF) return first;
        if (first >= 0xDC00 || s_.compare(pos_, 2, "\\u") != 0) {
            throw std::invalid_argument(ctx_ + ": unpaired Unicode surrogate");
        }
        pos_ += 2;
        const uint32_t second = read_hex_quad();
        if (second < 0xDC00 || second > 0xDFFF) {
            throw std::invalid_argument(ctx_ + ": invalid Unicode surrogate pair");
        }
        return 0x10000 + ((first - 0xD800) << 10) + (second - 0xDC00);
    }

    void copy_utf8(std::string& out) {
        const size_t start = pos_;
        const auto lead = static_cast<unsigned char>(s_[pos_++]);
        uint32_t scalar = 0;
        uint32_t minimum = 0;
        size_t remaining = 0;
        if (lead >= 0xC2 && lead <= 0xDF) {
            scalar = lead & 0x1F;
            minimum = 0x80;
            remaining = 1;
        } else if (lead >= 0xE0 && lead <= 0xEF) {
            scalar = lead & 0x0F;
            minimum = 0x800;
            remaining = 2;
        } else if (lead >= 0xF0 && lead <= 0xF4) {
            scalar = lead & 0x07;
            minimum = 0x10000;
            remaining = 3;
        } else {
            throw std::invalid_argument(ctx_ + ": invalid UTF-8 lead byte");
        }
        if (s_.size() - pos_ < remaining) {
            throw std::invalid_argument(ctx_ + ": truncated UTF-8");
        }
        for (size_t i = 0; i < remaining; ++i) {
            const auto byte = static_cast<unsigned char>(s_[pos_++]);
            if ((byte & 0xC0) != 0x80) {
                throw std::invalid_argument(ctx_ + ": invalid UTF-8 continuation");
            }
            scalar = (scalar << 6) | (byte & 0x3F);
        }
        if (scalar < minimum || scalar > 0x10FFFF || (scalar >= 0xD800 && scalar <= 0xDFFF)) {
            throw std::invalid_argument(ctx_ + ": invalid UTF-8 scalar");
        }
        out.append(s_, start, pos_ - start);
    }

    std::string parse_string_raw() {
        if (pos_ >= s_.size() || s_[pos_] != '"') {
            throw std::invalid_argument(ctx_ + ": expected string");
        }
        ++pos_;
        std::string res;
        while (pos_ < s_.size()) {
            const auto c = static_cast<unsigned char>(s_[pos_]);
            if (c >= 0x80) {
                copy_utf8(res);
                continue;
            }
            ++pos_;
            if (c == '"') return res;
            if (c == '\0' || c < 0x20) {
                throw std::invalid_argument(ctx_ + ": unescaped control character in string");
            }
            if (c != '\\') {
                res += static_cast<char>(c);
                continue;
            }
            if (pos_ >= s_.size()) {
                throw std::invalid_argument(ctx_ + ": incomplete escape sequence");
            }
            switch (s_[pos_++]) {
                case '"': res += '"'; break;
                case '\\': res += '\\'; break;
                case '/': res += '/'; break;
                case 'b': res += '\b'; break;
                case 'f': res += '\f'; break;
                case 'n': res += '\n'; break;
                case 'r': res += '\r'; break;
                case 't': res += '\t'; break;
                case 'u': append_utf8(res, read_unicode_escape()); break;
                default: throw std::invalid_argument(ctx_ + ": unsupported escape sequence");
            }
        }
        throw std::invalid_argument(ctx_ + ": unterminated string");
    }

    json::Value parse_number() {
        const size_t start = pos_;
        if (s_[pos_] == '-') ++pos_;
        if (pos_ >= s_.size() || !std::isdigit(static_cast<unsigned char>(s_[pos_]))) {
            throw std::invalid_argument(ctx_ + ": invalid JSON number");
        }
        if (s_[pos_] == '0') {
            ++pos_;
            if (pos_ < s_.size() && std::isdigit(static_cast<unsigned char>(s_[pos_]))) {
                throw std::invalid_argument(ctx_ + ": leading zeros forbidden in JSON number");
            }
        } else {
            while (pos_ < s_.size() && std::isdigit(static_cast<unsigned char>(s_[pos_]))) ++pos_;
        }
        bool is_float = false;
        if (pos_ < s_.size() && s_[pos_] == '.') {
            is_float = true;
            ++pos_;
            if (pos_ >= s_.size() || !std::isdigit(static_cast<unsigned char>(s_[pos_]))) {
                throw std::invalid_argument(ctx_ + ": expected digits after '.' in JSON number");
            }
            while (pos_ < s_.size() && std::isdigit(static_cast<unsigned char>(s_[pos_]))) ++pos_;
        }
        if (pos_ < s_.size() && (s_[pos_] == 'e' || s_[pos_] == 'E')) {
            is_float = true;
            ++pos_;
            if (pos_ < s_.size() && (s_[pos_] == '+' || s_[pos_] == '-')) ++pos_;
            if (pos_ >= s_.size() || !std::isdigit(static_cast<unsigned char>(s_[pos_]))) {
                throw std::invalid_argument(ctx_ + ": expected exponent digits in JSON number");
            }
            while (pos_ < s_.size() && std::isdigit(static_cast<unsigned char>(s_[pos_]))) ++pos_;
        }
        if (is_float) {
            std::string sub = s_.substr(start, pos_ - start);
            char* endp = nullptr;
            errno = 0;
            double dv = std::strtod(sub.c_str(), &endp);
            if (errno == ERANGE || endp != sub.c_str() + sub.size()) {
                throw std::invalid_argument(ctx_ + ": JSON float out of range");
            }
            return json::Value(dv);
        }
        int64_t iv = 0;
        auto fc = std::from_chars(s_.data() + start, s_.data() + pos_, iv);
        if (fc.ec != std::errc{} || fc.ptr != s_.data() + pos_) {
            throw std::invalid_argument(ctx_ + ": JSON integer outside int64 range");
        }
        return json::Value(iv);
    }

    json::Value parse_value(int depth) {
        if (depth > MAX_DEPTH) {
            throw std::invalid_argument(ctx_ + ": JSON nesting depth exceeds limit");
        }
        skip_ws();
        if (pos_ >= s_.size()) {
            throw std::invalid_argument(ctx_ + ": unexpected end of JSON input");
        }
        const char c = s_[pos_];
        if (c == 'n') {
            if (s_.compare(pos_, 4, "null") == 0) {
                pos_ += 4;
                return json::Value(nullptr);
            }
            throw std::invalid_argument(ctx_ + ": invalid JSON literal");
        }
        if (c == 't') {
            if (s_.compare(pos_, 4, "true") == 0) {
                pos_ += 4;
                return json::Value(true);
            }
            throw std::invalid_argument(ctx_ + ": invalid JSON literal");
        }
        if (c == 'f') {
            if (s_.compare(pos_, 5, "false") == 0) {
                pos_ += 5;
                return json::Value(false);
            }
            throw std::invalid_argument(ctx_ + ": invalid JSON literal");
        }
        if (c == '"') return json::Value(parse_string_raw());
        if (c == '-' || std::isdigit(static_cast<unsigned char>(c))) return parse_number();
        if (c == '[') {
            ++pos_;
            json::Value arr = json::Value::make_array();
            skip_ws();
            if (pos_ < s_.size() && s_[pos_] == ']') {
                ++pos_;
                return arr;
            }
            while (true) {
                arr.arr.push_back(parse_value(depth + 1));
                skip_ws();
                if (pos_ < s_.size() && s_[pos_] == ']') {
                    ++pos_;
                    return arr;
                }
                if (pos_ >= s_.size() || s_[pos_] != ',') {
                    throw std::invalid_argument(ctx_ + ": expected ',' or ']' in JSON array");
                }
                ++pos_;
            }
        }
        if (c == '{') {
            ++pos_;
            json::Value obj_val = json::Value::make_object();
            std::unordered_set<std::string> seen_keys;
            skip_ws();
            if (pos_ < s_.size() && s_[pos_] == '}') {
                ++pos_;
                return obj_val;
            }
            while (true) {
                skip_ws();
                std::string key = parse_string_raw();
                if (!seen_keys.insert(key).second) {
                    throw std::invalid_argument(ctx_ + ": duplicate JSON key '" + key + "'");
                }
                skip_ws();
                if (pos_ >= s_.size() || s_[pos_] != ':') {
                    throw std::invalid_argument(ctx_ + ": expected ':' in JSON object");
                }
                ++pos_;
                obj_val.obj.emplace(std::move(key), parse_value(depth + 1));
                skip_ws();
                if (pos_ < s_.size() && s_[pos_] == '}') {
                    ++pos_;
                    return obj_val;
                }
                if (pos_ >= s_.size() || s_[pos_] != ',') {
                    throw std::invalid_argument(ctx_ + ": expected ',' or '}' in JSON object");
                }
                ++pos_;
            }
        }
        throw std::invalid_argument(ctx_ + ": unexpected character in JSON");
    }
};

// --- Text Grammar Helpers ---

bool parse_exact_int64_token(const std::string& tok, int64_t& out) noexcept {
    if (tok.empty()) return false;
    size_t idx = 0;
    bool plus_prefix = false;
    if (tok[0] == '+' || tok[0] == '-') {
        if (tok.size() == 1) return false;
        plus_prefix = (tok[0] == '+');
        idx = 1;
    }
    for (size_t i = idx; i < tok.size(); ++i) {
        if (tok[i] < '0' || tok[i] > '9') return false;
    }
    const char* start = tok.data() + (plus_prefix ? 1 : 0);
    const char* end = tok.data() + tok.size();
    auto res = std::from_chars(start, end, out);
    return res.ec == std::errc{} && res.ptr == end;
}

bool split_ascii_ws(const std::string& line, std::vector<std::string>& toks) {
    toks.clear();
    size_t i = 0;
    const size_t n = line.size();
    while (i < n) {
        while (i < n && (line[i] == ' ' || line[i] == '\t')) ++i;
        if (i >= n) break;
        const size_t start = i;
        while (i < n && line[i] != ' ' && line[i] != '\t') {
            if (static_cast<unsigned char>(line[i]) < 0x20 && line[i] != '\t') {
                return false; // Unexpected control char
            }
            ++i;
        }
        toks.emplace_back(line, start, i - start);
    }
    return true;
}

bool is_comment_or_blank_tokens(const std::vector<std::string>& toks) noexcept {
    if (toks.empty()) return true;
    if (toks[0][0] == '#') return true;
    if (toks[0] == "c") return true;
    return false;
}

uint32_t parse_strict_uint32_k(const json::Value& k_val, const std::string& ctx) {
    if (!k_val.is_int()) {
        throw std::invalid_argument(ctx + ": 'k' must be an exact integer (boolean/float/string rejected)");
    }
    int64_t raw_k = k_val.as_int();
    if (raw_k < 0) {
        throw std::invalid_argument(ctx + ": negative k rejected: " + std::to_string(raw_k));
    }
    if (static_cast<uint64_t>(raw_k) > std::numeric_limits<uint32_t>::max()) {
        throw std::invalid_argument(ctx + ": k exceeds uint32 range: " + std::to_string(raw_k));
    }
    return static_cast<uint32_t>(raw_k);
}

void parse_exec_config_fields(
    const json::Value& obj_val,
    const std::string& ctx,
    bool& continue_on_error,
    bool& workload_max_work_set,
    uint64_t& workload_max_work
) {
    if (obj_val.contains("continue_on_error")) {
        if (!obj_val["continue_on_error"].is_bool()) {
            throw std::invalid_argument(ctx + ": 'continue_on_error' must be boolean");
        }
        if (obj_val["continue_on_error"].as_bool()) continue_on_error = true;
    }
    if (obj_val.contains("allow_recovery")) {
        if (!obj_val["allow_recovery"].is_bool()) {
            throw std::invalid_argument(ctx + ": 'allow_recovery' must be boolean");
        }
        if (obj_val["allow_recovery"].as_bool()) continue_on_error = true;
    }
    if (obj_val.contains("max_work")) {
        const auto& mw = obj_val["max_work"];
        if (!mw.is_int()) {
            throw std::invalid_argument(ctx + ": 'max_work' must be an exact positive integer");
        }
        int64_t raw_mw = mw.as_int();
        if (raw_mw <= 0) {
            throw std::invalid_argument(ctx + ": 'max_work' must be > 0, got " + std::to_string(raw_mw));
        }
        workload_max_work = static_cast<uint64_t>(raw_mw);
        workload_max_work_set = true;
    }
}

// --- Codec & IdMap Decoders for rf40-codec-v1 / rf40-dataset-manifest-v1 ---

struct DecodedIdMap {
    enum class Kind { IDENTITY, EXPLICIT_LIST, RAW_IDENTITY_SPARSE };
    Kind kind{Kind::IDENTITY};
    uint64_t count{0};
    std::vector<int64_t> ids{}; // For EXPLICIT_LIST (by dense index) or RAW_IDENTITY_SPARSE (sorted)

    static DecodedIdMap parse(const json::Value& m, const std::string& ctx) {
        if (!m.is_object() || !m.contains("kind") || !m["kind"].is_string()) {
            throw std::invalid_argument(ctx + ": missing string 'kind'");
        }
        DecodedIdMap out;
        const std::string& k = m["kind"].as_string();
        if (k == "identity") {
            if (m.obj.size() != 2 || !m.contains("count") || !m["count"].is_int()) {
                throw std::invalid_argument(ctx + ": identity mapping requires exact fields (kind, count)");
            }
            int64_t cnt = m["count"].as_int();
            if (cnt < 0 || static_cast<uint64_t>(cnt) > MAX_NATIVE_CODE) {
                throw std::invalid_argument(ctx + ": identity count outside native range");
            }
            out.kind = Kind::IDENTITY;
            out.count = static_cast<uint64_t>(cnt);
            return out;
        }
        if (k == "explicit_list") {
            if (m.obj.size() != 2 || !m.contains("external_ids") || !m["external_ids"].is_array()) {
                throw std::invalid_argument(ctx + ": explicit_list mapping requires exact fields (kind, external_ids)");
            }
            const auto& arr = m["external_ids"].as_array();
            ApxTypedCodec::check_capacity_limits(arr.size(), 0);
            out.kind = Kind::EXPLICIT_LIST;
            out.count = arr.size();
            out.ids.reserve(arr.size());
            std::unordered_set<int64_t> seen;
            seen.reserve(arr.size());
            for (const auto& item : arr) {
                if (!item.is_int()) {
                    throw std::invalid_argument(ctx + ": explicit_list entry must be integer");
                }
                int64_t v = item.as_int();
                if (!seen.insert(v).second) {
                    throw std::invalid_argument(ctx + ": duplicate external_id in explicit_list: " + std::to_string(v));
                }
                out.ids.push_back(v);
            }
            return out;
        }
        if (k == "raw_identity_sparse") {
            if (m.obj.size() != 2 || !m.contains("vertex_ids") || !m["vertex_ids"].is_array()) {
                throw std::invalid_argument(ctx + ": raw_identity_sparse mapping requires exact fields (kind, vertex_ids)");
            }
            const auto& arr = m["vertex_ids"].as_array();
            ApxTypedCodec::check_capacity_limits(arr.size(), 0);
            out.kind = Kind::RAW_IDENTITY_SPARSE;
            out.count = arr.size();
            out.ids.reserve(arr.size());
            for (size_t i = 0; i < arr.size(); ++i) {
                if (!arr[i].is_int()) {
                    throw std::invalid_argument(ctx + ": raw_identity_sparse vertex_id must be integer");
                }
                int64_t v = arr[i].as_int();
                if (i > 0 && v <= out.ids.back()) {
                    throw std::invalid_argument(ctx + ": raw_identity_sparse vertex_ids must be strictly ascending without duplicates");
                }
                out.ids.push_back(v);
            }
            return out;
        }
        throw std::invalid_argument(ctx + ": unsupported id_mapping kind '" + k + "'");
    }

    bool is_dense_identity() const {
        if (kind == Kind::IDENTITY) return true;
        for (size_t i = 0; i < ids.size(); ++i) {
            if (ids[i] != static_cast<int64_t>(i)) return false;
        }
        return true;
    }

    bool resolve_text_id(int64_t text_id, int64_t& out_external_id, bool require_exact_identity) const {
        if (kind == Kind::IDENTITY) {
            if (text_id < 0 || static_cast<uint64_t>(text_id) >= count) return false;
            out_external_id = text_id;
            return true;
        }
        if (kind == Kind::RAW_IDENTITY_SPARSE) {
            if (!std::binary_search(ids.begin(), ids.end(), text_id)) return false;
            out_external_id = text_id;
            return true;
        }
        // EXPLICIT_LIST
        if (text_id < 0 || static_cast<uint64_t>(text_id) >= count) return false;
        out_external_id = ids[static_cast<size_t>(text_id)];
        if (require_exact_identity && out_external_id != text_id) {
            return false;
        }
        return true;
    }
};

void parse_compact_label_table(
    const json::Value& tbl,
    const std::string& ctx,
    bool require_int_identity,
    std::unordered_map<int64_t, TypedLabel>& out_map,
    std::unordered_set<TypedLabel>& used_values
) {
    if (!tbl.is_object() || tbl.obj.size() != 2 ||
        !tbl.contains("kind") || !tbl["kind"].is_string() || tbl["kind"].as_string() != "compact_table" ||
        !tbl.contains("entries") || !tbl["entries"].is_array()) {
        throw std::invalid_argument(ctx + ": expected {kind:'compact_table', entries:[...]}");
    }
    for (const auto& rec : tbl["entries"].as_array()) {
        if (!rec.is_array() || rec.arr.size() != 3) {
            throw std::invalid_argument(ctx + ": entry must be [code, type, value]");
        }
        if (!rec.arr[0].is_int() || !rec.arr[1].is_string()) {
            throw std::invalid_argument(ctx + ": entry code must be int and type tag must be string");
        }
        int64_t code = rec.arr[0].as_int();
        if (code < 0 || static_cast<uint64_t>(code) > MAX_NATIVE_CODE) {
            throw std::invalid_argument(ctx + ": label code outside native uint32 range [0, UINT32_MAX-2]");
        }
        const std::string& tag = rec.arr[1].as_string();
        const auto& value = rec.arr[2];
        if (!value.is_int() && !value.is_string()) {
            throw std::invalid_argument(ctx + ": typed label value must be an integer or string");
        }
        TypedLabel val = value.is_int() ? TypedLabel::from_int(value.as_int()) : TypedLabel::from_string(value.as_string());
        if (tag == "int" && val.type != LabelType::INT64) {
            throw std::invalid_argument(ctx + ": type tag 'int' disagrees with non-int value");
        }
        if (tag == "str" && val.type != LabelType::STRING) {
            throw std::invalid_argument(ctx + ": type tag 'str' disagrees with non-str value");
        }
        if (tag != "int" && tag != "str") {
            throw std::invalid_argument(ctx + ": unsupported label type tag '" + tag + "'");
        }
        if (require_int_identity && (val.type != LabelType::INT64 || val.int_val != code)) {
            throw std::invalid_argument(ctx + ": numeric_preserved=true contradicts non-identity entry");
        }
        if (out_map.find(code) != out_map.end()) {
            throw std::invalid_argument(ctx + ": duplicate label code " + std::to_string(code));
        }
        if (!used_values.insert(val).second) {
            throw std::invalid_argument(ctx + ": duplicate typed label value in mapping table");
        }
        out_map.emplace(code, std::move(val));
    }
}

void apply_canonical_ordering(
    std::vector<int64_t>& q_ext_vids,
    std::vector<TypedLabel>& q_v_labels,
    std::vector<std::tuple<int64_t, int64_t, TypedLabel>>& q_ext_edges,
    std::vector<std::pair<int64_t, TypedLabel>>& g_ext_vertices,
    std::vector<std::tuple<int64_t, int64_t, TypedLabel>>& g_ext_edges,
    ApxTypedCodec& codec,
    uint32_t& num_q,
    std::vector<uint32_t>& q_dense_vlabels,
    std::vector<QueryEdge>& q_dense_edges,
    std::vector<std::pair<uint32_t, uint32_t>>& base_vertices,
    std::vector<std::tuple<uint32_t, uint32_t, uint32_t>>& base_edges
) {
    // 1. Canonical sorted typed label interning (vertex namespace, edge namespace)
    std::vector<TypedLabel> all_vlbls;
    all_vlbls.reserve(q_v_labels.size() + g_ext_vertices.size());
    for (const auto& l : q_v_labels) all_vlbls.push_back(l);
    for (const auto& gv : g_ext_vertices) all_vlbls.push_back(gv.second);
    std::sort(all_vlbls.begin(), all_vlbls.end());
    all_vlbls.erase(std::unique(all_vlbls.begin(), all_vlbls.end()), all_vlbls.end());
    for (const auto& l : all_vlbls) codec.intern_vertex_label(l);

    std::vector<TypedLabel> all_elbls;
    all_elbls.reserve(q_ext_edges.size() + g_ext_edges.size());
    for (const auto& qe : q_ext_edges) all_elbls.push_back(std::get<2>(qe));
    for (const auto& ge : g_ext_edges) all_elbls.push_back(std::get<2>(ge));
    std::sort(all_elbls.begin(), all_elbls.end());
    all_elbls.erase(std::unique(all_elbls.begin(), all_elbls.end()), all_elbls.end());
    for (const auto& l : all_elbls) codec.intern_edge_label(l);

    // 2. Canonical ascending external ID ordering for Q and G
    std::vector<size_t> q_perm(q_ext_vids.size());
    for (size_t i = 0; i < q_perm.size(); ++i) q_perm[i] = i;
    std::sort(q_perm.begin(), q_perm.end(), [&](size_t a, size_t b) {
        return q_ext_vids[a] < q_ext_vids[b];
    });
    for (size_t idx : q_perm) codec.intern_query_vertex(q_ext_vids[idx]);

    num_q = static_cast<uint32_t>(q_ext_vids.size());
    q_dense_vlabels.assign(num_q, 0);
    for (size_t i = 0; i < q_ext_vids.size(); ++i) {
        q_dense_vlabels[codec.get_query_vertex(q_ext_vids[i])] = codec.get_vertex_label_id(q_v_labels[i]);
    }

    std::vector<std::tuple<int64_t, int64_t, TypedLabel>> sorted_qe = q_ext_edges;
    for (auto& qe : sorted_qe) {
        if (std::get<0>(qe) > std::get<1>(qe)) std::swap(std::get<0>(qe), std::get<1>(qe));
    }
    std::sort(sorted_qe.begin(), sorted_qe.end(), [](const auto& a, const auto& b) {
        if (std::get<0>(a) != std::get<0>(b)) return std::get<0>(a) < std::get<0>(b);
        return std::get<1>(a) < std::get<1>(b);
    });
    q_dense_edges.clear();
    q_dense_edges.reserve(sorted_qe.size());
    for (const auto& qe : sorted_qe) {
        q_dense_edges.push_back({
            codec.get_query_vertex(std::get<0>(qe)),
            codec.get_query_vertex(std::get<1>(qe)),
            codec.get_edge_label_id(std::get<2>(qe))
        });
    }

    std::sort(g_ext_vertices.begin(), g_ext_vertices.end(), [](const auto& a, const auto& b) {
        return a.first < b.first;
    });
    base_vertices.clear();
    base_vertices.reserve(g_ext_vertices.size());
    for (const auto& gv : g_ext_vertices) {
        uint32_t du = codec.intern_data_vertex(gv.first);
        uint32_t dl = codec.intern_vertex_label(gv.second);
        base_vertices.emplace_back(du, dl);
    }

    base_edges.clear();
    base_edges.reserve(g_ext_edges.size());
    for (const auto& ge : g_ext_edges) {
        uint32_t du = codec.intern_data_vertex(std::get<0>(ge));
        uint32_t dv = codec.intern_data_vertex(std::get<1>(ge));
        uint32_t dl = codec.get_edge_label_id(std::get<2>(ge));
        base_edges.emplace_back(du, dv, dl);
    }
}

void canonicalize_compact_data_vertices_only(
    ApxTypedCodec& codec,
    std::vector<std::pair<uint32_t, uint32_t>>& base_vertices,
    std::vector<std::tuple<uint32_t, uint32_t, uint32_t>>& base_edges
) {
    // Reorder G dense vertex IDs ascending by external ID without allocating TypedLabel strings.
    const size_t n = codec.data_vertices_count();
    if (n <= 1) return;
    bool already_sorted = true;
    int64_t prev = codec.decode_data_vertex(0);
    for (size_t i = 1; i < n; ++i) {
        int64_t cur = codec.decode_data_vertex(static_cast<uint32_t>(i));
        if (cur < prev) {
            already_sorted = false;
            break;
        }
        prev = cur;
    }
    if (already_sorted) return;

    std::vector<uint32_t> order(n);
    for (size_t i = 0; i < n; ++i) order[i] = static_cast<uint32_t>(i);
    std::sort(order.begin(), order.end(), [&](uint32_t a, uint32_t b) {
        return codec.decode_data_vertex(a) < codec.decode_data_vertex(b);
    });

    std::vector<uint32_t> old_to_new(n);
    std::vector<uint32_t> v_labels_old(n, 0);
    for (const auto& vp : base_vertices) v_labels_old[vp.first] = vp.second;

    ApxTypedCodec new_codec;
    for (uint32_t qd = 0; qd < codec.query_vertices_count(); ++qd) {
        new_codec.intern_query_vertex(codec.decode_query_vertex(qd));
    }
    for (uint32_t vl = 0; vl < codec.vertex_labels_count(); ++vl) {
        new_codec.intern_vertex_label(codec.decode_vertex_label(vl));
    }
    for (uint32_t el = 0; el < codec.edge_labels_count(); ++el) {
        new_codec.intern_edge_label(codec.decode_edge_label(el));
    }
    for (size_t new_id = 0; new_id < n; ++new_id) {
        uint32_t old_id = order[new_id];
        old_to_new[old_id] = static_cast<uint32_t>(new_id);
        uint32_t assigned = new_codec.intern_data_vertex(codec.decode_data_vertex(old_id));
        base_vertices[new_id] = {assigned, v_labels_old[old_id]};
    }
    for (auto& ep : base_edges) {
        std::get<0>(ep) = old_to_new[std::get<0>(ep)];
        std::get<1>(ep) = old_to_new[std::get<1>(ep)];
    }
    codec = std::move(new_codec);
}

uint64_t compute_simulated_peak_edges(const CommonWorkloadInput& input, uint64_t max_edges) {
    // Sort a compact index and apply stream effects in a sparse overlay.
    using Edge = std::pair<uint64_t, uint32_t>;
    std::vector<Edge> base;
    base.reserve(input.base_edges.size());
    for (const auto& [u, v, label] : input.base_edges) {
        base.emplace_back(ApxAuthoritativeGraph::make_edge_key(u, v), label);
    }
    std::sort(base.begin(), base.end());
    if (std::adjacent_find(base.begin(), base.end(), [](const Edge& a, const Edge& b) {
            return a.first == b.first;
        }) != base.end()) {
        throw std::invalid_argument("Duplicate undirected edge in initial graph");
    }

    std::unordered_map<uint64_t, std::optional<TypedLabel>> delta;
    uint64_t count = base.size();
    uint64_t peak = count;
    for (const auto& update : input.updates) {
        const auto& codec = input.codec;
        if (!codec.has_data_vertex(update.ext_u) || !codec.has_data_vertex(update.ext_v) || update.ext_u == update.ext_v) {
            throw std::invalid_argument("Stream validation found an undeclared endpoint or self-loop");
        }
        const auto key = ApxAuthoritativeGraph::make_edge_key(
            codec.get_data_vertex(update.ext_u), codec.get_data_vertex(update.ext_v));
        const auto changed = delta.find(key);
        const auto original = std::lower_bound(base.begin(), base.end(), Edge{key, 0});
        const bool base_exists = original != base.end() && original->first == key;
        const bool exists = changed != delta.end() ? changed->second.has_value() : base_exists;
        if (update.op == UpdateOp::INSERT) {
            if (exists) throw std::invalid_argument("Stream validation found a duplicate edge insert");
            delta[key] = update.label;
            peak = std::max(peak, ++count);
            if (peak > max_edges) throw NativeResourceLimitException("Stream peak edge count exceeds max_edges");
        } else {
            if (!exists) throw std::invalid_argument("Stream validation found a nonexistent edge delete");
            const auto matches_label = changed != delta.end()
                ? *changed->second == update.label
                : codec.has_edge_label(update.label) && codec.get_edge_label_id(update.label) == original->second;
            if (!matches_label) throw std::invalid_argument("Stream validation found a wrong-label delete");
            delta[key] = std::nullopt;
            --count;
        }
    }
    return peak;
}

void parse_static_text_graph(
    const std::string& path,
    const std::string& tag,
    uint64_t max_file_bytes,
    uint64_t max_line_bytes,
    uint64_t max_vertices,
    uint64_t max_edges,
    const HarnessOptions& opts,
    std::string& out_sha256,
    uint64_t& out_file_bytes,
    const std::function<void(int64_t vid, int64_t vlabel)>& on_vertex,
    const std::function<void(int64_t u, int64_t v, int64_t elabel)>& on_edge
) {
    uint64_t v_cnt = 0;
    uint64_t e_cnt = 0;
    std::vector<std::string> toks;
    stream_regular_file_lines_hashed(
        path, max_file_bytes, max_line_bytes, opts, out_sha256, out_file_bytes,
        [&](size_t lineno, const std::string& line) {
            if (!split_ascii_ws(line, toks)) {
                throw std::invalid_argument(tag + ":" + std::to_string(lineno) + ": invalid control character");
            }
            if (is_comment_or_blank_tokens(toks)) return;

            if (toks[0] == "v") {
                if (toks.size() != 3) {
                    throw std::invalid_argument(tag + ":" + std::to_string(lineno) + ": vertex line must have 3 tokens 'v ID LABEL'");
                }
                ++v_cnt;
                if (v_cnt > max_vertices) {
                    throw NativeResourceLimitException(tag + ": vertex count exceeds limit (" + std::to_string(max_vertices) + ")");
                }
                int64_t vid = 0;
                int64_t vlbl = 0;
                if (!parse_exact_int64_token(toks[1], vid) || !parse_exact_int64_token(toks[2], vlbl)) {
                    throw std::invalid_argument(tag + ":" + std::to_string(lineno) + ": invalid integer token in vertex record");
                }
                on_vertex(vid, vlbl);
            } else if (toks[0] == "e") {
                if (toks.size() != 4) {
                    throw std::invalid_argument(tag + ":" + std::to_string(lineno) + ": edge line must have 4 tokens 'e U V LABEL'");
                }
                ++e_cnt;
                if (e_cnt > max_edges) {
                    throw NativeResourceLimitException(tag + ": edge count exceeds limit (" + std::to_string(max_edges) + ")");
                }
                int64_t u = 0, v = 0, elbl = 0;
                if (!parse_exact_int64_token(toks[1], u) ||
                    !parse_exact_int64_token(toks[2], v) ||
                    !parse_exact_int64_token(toks[3], elbl)) {
                    throw std::invalid_argument(tag + ":" + std::to_string(lineno) + ": invalid integer token in edge record");
                }
                if (u == v) {
                    throw std::invalid_argument(tag + ":" + std::to_string(lineno) + ": self-loop edge forbidden");
                }
                on_edge(u, v, elbl);
            } else {
                throw std::invalid_argument(tag + ":" + std::to_string(lineno) + ": expected 'v' or 'e', got '" + toks[0] + "'");
            }
        }
    );
    if (v_cnt == 0) {
        throw std::invalid_argument(tag + ": graph cannot be empty (0 vertices)");
    }
}

void parse_text_stream_updates(
    const std::string& path,
    uint64_t max_file_bytes,
    uint64_t max_line_bytes,
    uint64_t max_updates,
    const HarnessOptions& opts,
    std::string& out_sha256,
    uint64_t& out_file_bytes,
    const std::function<void(UpdateOp op, int64_t u, int64_t v, int64_t label)>& on_update
) {
    uint64_t u_cnt = 0;
    std::vector<std::string> toks;
    stream_regular_file_lines_hashed(
        path, max_file_bytes, max_line_bytes, opts, out_sha256, out_file_bytes,
        [&](size_t lineno, const std::string& line) {
            if (!split_ascii_ws(line, toks)) {
                throw std::invalid_argument("stream:" + std::to_string(lineno) + ": invalid control character");
            }
            if (is_comment_or_blank_tokens(toks)) return;
            if (toks.size() != 4 || (toks[0] != "e" && toks[0] != "-e")) {
                throw std::invalid_argument("stream:" + std::to_string(lineno) + ": expected 'e U V LABEL' or '-e U V LABEL'");
            }
            ++u_cnt;
            if (u_cnt > max_updates) {
                throw NativeResourceLimitException("stream: update count exceeds limit (" + std::to_string(max_updates) + ")");
            }
            int64_t u = 0, v = 0, elbl = 0;
            if (!parse_exact_int64_token(toks[1], u) ||
                !parse_exact_int64_token(toks[2], v) ||
                !parse_exact_int64_token(toks[3], elbl)) {
                throw std::invalid_argument("stream:" + std::to_string(lineno) + ": invalid integer token in update record");
            }
            on_update(toks[0] == "e" ? UpdateOp::INSERT : UpdateOp::DELETE, u, v, elbl);
        }
    );
}

void check_incomplete_managed_bundle_markers(const fs::path& dir, const std::string& manifest_path) {
    std::error_code ec;
    if (!fs::exists(dir, ec) || !fs::is_directory(dir, ec)) return;
    if (fs::exists(dir / "metadata.json", ec)) {
        throw std::invalid_argument(
            "Found metadata.json at '" + dir.string() + "' (lossless archival bundle rf40-meta-v2 / if2-step2.2-v1 is deferred to Python convert_graph_format.py; missing manifest.json at " + manifest_path + ")"
        );
    }
    bool managed_marker = fs::exists(dir / ".rf40-managed", ec) ||
                          fs::exists(dir / "codec.json", ec) ||
                          fs::exists(dir / "runs", ec);
    if (!managed_marker) {
        for (const auto& ent : fs::directory_iterator(dir, ec)) {
            const std::string fname = ent.path().filename().string();
            if (fname.rfind(".rf40-stage-", 0) == 0 || fname.rfind(".rf40-tmp-", 0) == 0 || fname.rfind(".if2-stage-", 0) == 0) {
                managed_marker = true;
                break;
            }
        }
    }
    if (managed_marker) {
        throw std::invalid_argument("Incomplete managed bundle detected at '" + dir.string() + "' (missing valid manifest.json)");
    }
}

} // namespace

json::Value parse_json_strict_unique(const std::string& src, const std::string& context) {
    StrictJsonParser parser(src, context);
    return parser.parse_root();
}

NativeResourceLimits resolve_native_admission(const HarnessOptions& opts) {
    auto limits = opts.resource_limits;
    const NativeResourceLimits defaults;
    if (opts.resource_policy == ResourcePolicy::FULL) {
        // SHA-256 encodes the input length in bits. File offsets, line indices
        // and materialized metadata must also fit their storage types.
        const uint64_t file_cap = std::min({
            static_cast<uint64_t>(std::numeric_limits<off_t>::max()),
            static_cast<uint64_t>(std::numeric_limits<size_t>::max()),
            std::numeric_limits<uint64_t>::max() / 8
        });
        const uint64_t string_cap = std::min(file_cap, static_cast<uint64_t>(std::string{}.max_size()));
        const uint64_t update_cap = std::min(
            static_cast<uint64_t>(std::numeric_limits<uint32_t>::max()),
            static_cast<uint64_t>(std::vector<CommonUpdateRecord>{}.max_size())
        );
        const auto resolve_limit = [](uint64_t requested, bool specified, uint64_t cap, const char* flag) {
            if (!specified) return cap;
            if (requested > cap) {
                throw NativeCliConflictException(std::string(flag) + " exceeds the native representation limit");
            }
            return requested;
        };
        limits.max_input_bytes = resolve_limit(limits.max_input_bytes, opts.max_input_bytes_set, file_cap, "--max-input-bytes");
        limits.max_line_bytes = resolve_limit(limits.max_line_bytes, opts.max_line_bytes_set, string_cap, "--max-line-bytes");
        limits.max_metadata_bytes = resolve_limit(limits.max_metadata_bytes, opts.max_metadata_bytes_set, string_cap, "--max-metadata-bytes");
        limits.max_updates = resolve_limit(limits.max_updates, opts.max_updates_set, update_cap, "--max-updates");
    } else {
        if (limits.max_input_bytes > defaults.max_input_bytes) {
            throw NativeCliConflictException("--max-input-bytes exceeds the default admission ceiling");
        }
        if (limits.max_line_bytes > defaults.max_line_bytes) {
            throw NativeCliConflictException("--max-line-bytes exceeds the default admission ceiling");
        }
        if (limits.max_metadata_bytes > defaults.max_metadata_bytes) {
            throw NativeCliConflictException("--max-metadata-bytes exceeds the default admission ceiling");
        }
        if (limits.max_updates > defaults.max_updates) {
            throw NativeCliConflictException("Graph count limit exceeds the supported default admission ceiling");
        }
    }
    if (limits.max_vertices > defaults.max_vertices || limits.max_edges > defaults.max_edges
        || limits.max_query_vertices > defaults.max_query_vertices) {
        throw NativeCliConflictException("Graph count limit exceeds the supported default admission ceiling");
    }
    return limits;
}

InputMode resolve_and_validate_input_mode(const HarnessOptions& opts) {
    if (opts.input_mode != InputMode::UNSPECIFIED) {
        return opts.input_mode;
    }
    const bool has_wl = !opts.workload_path.empty();
    const bool has_man = !opts.manifest_path.empty();
    const bool has_d = !opts.data_graph_path.empty();
    const bool has_q = !opts.query_graph_path.empty();
    const bool has_u = !opts.stream_path.empty();
    const bool has_any_raw = has_d || has_q || has_u || opts.cli_k_set;

    if (has_wl) {
        if (opts.explicit_resource_limits) {
            throw NativeCliConflictException("Graph admission flags require a Graph input mode");
        }
        if (has_man || has_any_raw) {
            throw NativeCliConflictException("--workload cannot be combined with --manifest, -d, -q, -u, or -k");
        }
        if (opts.explicit_ordering_policy || opts.validate_only) {
            throw NativeCliConflictException("Ordering policy and validate-only are available for graph input only");
        }
        return InputMode::LEGACY_JSON;
    }
    if (has_man) {
        if (has_d || has_u) {
            throw NativeCliConflictException("--manifest cannot be combined with overriding -d/--data-graph or -u/--stream");
        }
        return InputMode::MANIFEST;
    }
    if (has_d || has_q || has_u) {
        if (!has_d || !has_q || !has_u || !opts.cli_k_set) {
            throw NativeCliConflictException("Raw graph input mode requires all of -d/--data-graph, -q/--query-graph, -u/--stream, and -k/--k");
        }
        return InputMode::RAW_TEXT;
    }
    throw NativeCliConflictException("Missing input source: specify --workload, --manifest, or raw (-d, -q, -u, -k)");
}

CommonWorkloadInput load_raw_text_workload(const HarnessOptions& opts) {
    CommonWorkloadInput common;
    common.ordering_policy = opts.ordering_policy;
    common.case_id = fs::path(opts.data_graph_path).stem().string();
    if (common.case_id.empty()) common.case_id = "raw_native";
    common.k = opts.cli_k;
    common.continue_on_error = opts.continue_on_error;
    common.provenance.input_format = "raw_text";
    common.provenance.numeric_preserved = true;

    const auto& lim = opts.resource_limits;

    // 1. Parse Query Graph (bounded by max_query_vertices)
    std::vector<int64_t> q_ext_vids;
    std::vector<int64_t> q_raw_vlbls;
    std::unordered_set<int64_t> q_seen_v;
    std::unordered_set<uint64_t> q_seen_edges;
    std::unordered_map<int64_t, uint32_t> q_ext_to_dense_tmp;
    struct RawQEdge { int64_t u; int64_t v; int64_t label; };
    std::vector<RawQEdge> q_edges_raw;

    uint64_t q_bytes = 0;
    parse_static_text_graph(
        opts.query_graph_path, "query.graph",
        lim.max_input_bytes, lim.max_line_bytes, lim.max_query_vertices, lim.max_edges, opts,
        common.provenance.query_graph_sha256, q_bytes,
        [&](int64_t vid, int64_t vlbl) {
            if (!q_seen_v.insert(vid).second) {
                throw std::invalid_argument("query.graph: duplicate vertex ID " + std::to_string(vid));
            }
            uint32_t idx = static_cast<uint32_t>(q_ext_vids.size());
            q_ext_to_dense_tmp[vid] = idx;
            q_ext_vids.push_back(vid);
            q_raw_vlbls.push_back(vlbl);
        },
        [&](int64_t u, int64_t v, int64_t elbl) {
            auto iu = q_ext_to_dense_tmp.find(u);
            auto iv = q_ext_to_dense_tmp.find(v);
            if (iu == q_ext_to_dense_tmp.end() || iv == q_ext_to_dense_tmp.end()) {
                throw std::invalid_argument("query.graph: undeclared edge endpoint (" + std::to_string(u) + ", " + std::to_string(v) + ")");
            }
            uint64_t ek = ApxAuthoritativeGraph::make_edge_key(iu->second, iv->second);
            if (!q_seen_edges.insert(ek).second) {
                throw std::invalid_argument("query.graph: duplicate undirected edge");
            }
            q_edges_raw.push_back({u, v, elbl});
        }
    );

    if (opts.ordering_policy == OrderingPolicy::CANONICAL) {
        std::vector<TypedLabel> q_lbls;
        std::vector<std::tuple<int64_t, int64_t, TypedLabel>> q_edges_typed;
        std::vector<std::pair<int64_t, TypedLabel>> g_verts_tmp;
        std::vector<std::tuple<int64_t, int64_t, TypedLabel>> g_edges_tmp;
        uint64_t d_bytes = 0;
        std::unordered_set<int64_t> d_seen_v;
        parse_static_text_graph(
            opts.data_graph_path, "data.graph",
            lim.max_input_bytes, lim.max_line_bytes, lim.max_vertices, lim.max_edges, opts,
            common.provenance.data_graph_sha256, d_bytes,
            [&](int64_t vid, int64_t vlbl) {
                if (!d_seen_v.insert(vid).second) {
                    throw std::invalid_argument("data.graph: duplicate vertex ID " + std::to_string(vid));
                }
                g_verts_tmp.emplace_back(vid, TypedLabel::from_int(vlbl));
            },
            [&](int64_t u, int64_t v, int64_t elbl) {
                if (d_seen_v.find(u) == d_seen_v.end() || d_seen_v.find(v) == d_seen_v.end()) {
                    throw std::invalid_argument("data.graph: undeclared edge endpoint");
                }
                g_edges_tmp.emplace_back(u, v, TypedLabel::from_int(elbl));
            }
        );
        q_lbls.reserve(q_raw_vlbls.size());
        for (int64_t lv : q_raw_vlbls) q_lbls.push_back(TypedLabel::from_int(lv));
        q_edges_typed.reserve(q_edges_raw.size());
        for (const auto& qe : q_edges_raw) q_edges_typed.emplace_back(qe.u, qe.v, TypedLabel::from_int(qe.label));
        apply_canonical_ordering(
            q_ext_vids, q_lbls, q_edges_typed, g_verts_tmp, g_edges_tmp, common.codec,
            common.num_q_vertices, common.q_dense_vlabels, common.q_dense_edges,
            common.base_vertices, common.base_edges
        );
    } else {
        // Low-memory direct interning preserving text encounter order
        for (size_t i = 0; i < q_ext_vids.size(); ++i) {
            common.codec.intern_query_vertex(q_ext_vids[i]);
            common.codec.intern_vertex_label(TypedLabel::from_int(q_raw_vlbls[i]));
        }
        common.num_q_vertices = static_cast<uint32_t>(q_ext_vids.size());
        common.q_dense_vlabels.assign(common.num_q_vertices, 0);
        for (size_t i = 0; i < q_ext_vids.size(); ++i) {
            common.q_dense_vlabels[i] = common.codec.get_vertex_label_id(TypedLabel::from_int(q_raw_vlbls[i]));
        }
        common.q_dense_edges.reserve(q_edges_raw.size());
        for (const auto& qe : q_edges_raw) {
            uint32_t du = common.codec.get_query_vertex(qe.u);
            uint32_t dv = common.codec.get_query_vertex(qe.v);
            uint32_t dl = common.codec.intern_edge_label(TypedLabel::from_int(qe.label));
            common.q_dense_edges.push_back({du, dv, dl});
        }

        uint64_t d_bytes = 0;
        parse_static_text_graph(
            opts.data_graph_path, "data.graph",
            lim.max_input_bytes, lim.max_line_bytes, lim.max_vertices, lim.max_edges, opts,
            common.provenance.data_graph_sha256, d_bytes,
            [&](int64_t vid, int64_t vlbl) {
                if (common.codec.has_data_vertex(vid)) {
                    throw std::invalid_argument("data.graph: duplicate vertex ID " + std::to_string(vid));
                }
                uint32_t du = common.codec.intern_data_vertex(vid);
                uint32_t dl = common.codec.intern_vertex_label(TypedLabel::from_int(vlbl));
                common.base_vertices.emplace_back(du, dl);
            },
            [&](int64_t u, int64_t v, int64_t elbl) {
                if (!common.codec.has_data_vertex(u) || !common.codec.has_data_vertex(v)) {
                    throw std::invalid_argument("data.graph: undeclared edge endpoint (" + std::to_string(u) + ", " + std::to_string(v) + ")");
                }
                uint32_t du = common.codec.get_data_vertex(u);
                uint32_t dv = common.codec.get_data_vertex(v);
                uint32_t dl = common.codec.intern_edge_label(TypedLabel::from_int(elbl));
                common.base_edges.emplace_back(du, dv, dl);
            }
        );
    }

    uint64_t s_bytes = 0;
    parse_text_stream_updates(
        opts.stream_path, lim.max_input_bytes, lim.max_line_bytes, lim.max_updates, opts,
        common.provenance.stream_sha256, s_bytes,
        [&](UpdateOp op, int64_t u, int64_t v, int64_t elbl) {
            CommonUpdateRecord rec;
            rec.op = op;
            rec.ext_u = u;
            rec.ext_v = v;
            rec.label = TypedLabel::from_int(elbl);
            common.updates.push_back(std::move(rec));
        }
    );

    if (opts.validate_only) {
        compute_simulated_peak_edges(common, lim.max_edges);
        common.provenance.peak_edges_checked = true;
    }
    return common;
}

CommonWorkloadInput load_manifest_workload(const HarnessOptions& opts) {
    CommonWorkloadInput common;
    common.ordering_policy = opts.ordering_policy;
    const auto& lim = opts.resource_limits;

    const fs::path manifest_p(opts.manifest_path);
    const fs::path man_dir = manifest_p.parent_path().empty() ? fs::current_path() : manifest_p.parent_path();

    // Pre-check incomplete managed directory markers if manifest file is absent
    std::error_code ec;
    if (!fs::exists(manifest_p, ec)) {
        check_incomplete_managed_bundle_markers(man_dir, opts.manifest_path);
        throw NativeIoException("Manifest file does not exist: " + opts.manifest_path);
    }

    std::string man_bytes;
    uint64_t man_sz = 0;
    read_regular_file_bytes_and_sha256(
        opts.manifest_path, lim.max_metadata_bytes, opts,
        man_bytes, common.provenance.manifest_sha256, man_sz
    );
    json::Value man = parse_json_strict_unique(man_bytes, "manifest.json");
    std::string().swap(man_bytes);

    if (!man.is_object()) {
        throw std::invalid_argument("manifest.json: root must be JSON object");
    }
    if (man.contains("metadata_version") && !man.contains("manifest_schema")) {
        throw std::invalid_argument(
            "Archival lossless bundle metadata_version is deferred to Python convert_graph_format.py; native --manifest requires rf40-dataset-manifest-v1"
        );
    }
    for (const char* req : {"manifest_schema", "storage_mode", "dataset_id", "codec_version", "codec_path", "data_graph_path", "file_sha256"}) {
        if (!man.contains(req)) {
            throw std::invalid_argument(std::string("manifest.json: missing required field '") + req + "'");
        }
    }
    if (!man["manifest_schema"].is_string() || man["manifest_schema"].as_string() != "rf40-dataset-manifest-v1") {
        throw std::invalid_argument("manifest.json: unsupported manifest_schema");
    }
    if (!man["storage_mode"].is_string()) {
        throw std::invalid_argument("manifest.json: storage_mode must be string");
    }
    const std::string& storage_mode = man["storage_mode"].as_string();
    if (storage_mode != "dataset" && storage_mode != "registered_native_dataset") {
        throw std::invalid_argument("manifest.json: unsupported storage_mode '" + storage_mode + "'");
    }
    const bool is_registered = (storage_mode == "registered_native_dataset");

    if (!man["dataset_id"].is_string() || man["dataset_id"].as_string().empty()) {
        throw std::invalid_argument("manifest.json: dataset_id must be non-empty string");
    }
    const std::string& ds_id = man["dataset_id"].as_string();
    if (!man["codec_version"].is_int() || man["codec_version"].as_int() < 1) {
        throw std::invalid_argument("manifest.json: codec_version must be integer >= 1");
    }
    const int64_t m_cver = man["codec_version"].as_int();

    const auto& digests = man["file_sha256"];
    if (!digests.is_object()) {
        throw std::invalid_argument("manifest.json: file_sha256 must be JSON object");
    }
    auto require_hex64 = [&](const char* key) -> std::string {
        if (!digests.contains(key) || !digests[key].is_string() || !is_lower_hex64(digests[key].as_string())) {
            throw std::invalid_argument(std::string("manifest.json: missing or invalid file_sha256.") + key);
        }
        return digests[key].as_string();
    };
    const std::string exp_codec_sha = require_hex64("codec_json");
    const std::string exp_data_sha = require_hex64("data_graph");
    if (man.contains("codec_sha256")) {
        if (!man["codec_sha256"].is_string() || man["codec_sha256"].as_string() != exp_codec_sha) {
            throw std::invalid_argument("manifest.json: codec_sha256 disagrees with file_sha256.codec_json");
        }
    }

    auto resolve_man_path = [&](const std::string& raw) -> std::string {
        if (raw.empty() || raw.find('\0') != std::string::npos) {
            throw std::invalid_argument("manifest.json: path must be nonempty and contain no NUL");
        }
        fs::path p(raw);
        if (p.is_absolute()) return p.lexically_normal().string();
        return (man_dir / p).lexically_normal().string();
    };

    if (!man["codec_path"].is_string() || !man["data_graph_path"].is_string()) {
        throw std::invalid_argument("manifest.json: codec_path and data_graph_path must be strings");
    }
    const std::string codec_path = resolve_man_path(man["codec_path"].as_string());
    const std::string data_path = resolve_man_path(man["data_graph_path"].as_string());

    bool external_raw_query = false;
    std::string query_path;
    std::string exp_query_sha;
    const bool has_man_query = man.contains("query_graph_path") && !man["query_graph_path"].is_null();
    if (!has_man_query) {
        if (opts.query_graph_path.empty()) {
            throw std::invalid_argument(
                "Manifest lacks query_graph_path: data-only or data+stream registration is not an executable workload without query and k"
            );
        }
        if (!is_registered) {
            throw NativeCliConflictException("Encoded dataset manifest without query_graph_path cannot combine with external -q/--query-graph");
        }
        external_raw_query = true;
        query_path = opts.query_graph_path;
    } else {
        if (!opts.query_graph_path.empty()) {
            throw NativeCliConflictException("--manifest already declares query_graph_path; cannot override with -q/--query-graph");
        }
        if (!man["query_graph_path"].is_string()) {
            throw std::invalid_argument("manifest.json: query_graph_path must be string");
        }
        query_path = resolve_man_path(man["query_graph_path"].as_string());
        exp_query_sha = require_hex64("query_graph");
    }

    if (!man.contains("stream_path") || !man["stream_path"].is_string()) {
        throw std::invalid_argument("manifest.json: stream_path is required for stream execution");
    }
    const std::string stream_path = resolve_man_path(man["stream_path"].as_string());
    const std::string exp_stream_sha = require_hex64("stream_update");

    // Validate k parity
    const bool has_man_k = man.contains("k") && !man["k"].is_null();
    if (has_man_k) {
        common.k = parse_strict_uint32_k(man["k"], "manifest.json");
        if (opts.cli_k_set && opts.cli_k != common.k) {
            throw NativeCliConflictException("--k disagrees with manifest.k");
        }
    } else {
        if (!external_raw_query) {
            throw std::invalid_argument("Complete manifest requires an integer k");
        }
        if (!opts.cli_k_set) {
            throw NativeCliConflictException("Supply -k/--k with the external registered query");
        }
        common.k = opts.cli_k;
    }

    for (const char* name : {"max_work", "continue_on_error", "allow_recovery", "exec_config",
                             "execution_config", "engine", "execution_purpose", "fault"}) {
        if (man.contains(name)) throw std::invalid_argument(std::string("Unexpected manifest execution field: ") + name);
    }

    // Execution config & case_id
    common.case_id = ds_id;
    if (man.contains("case_id")) {
        if (man["case_id"].is_string()) common.case_id = man["case_id"].as_string();
        else if (man["case_id"].is_int()) common.case_id = std::to_string(man["case_id"].as_int());
        else throw std::invalid_argument("manifest.json: invalid case_id type");
    }
    common.continue_on_error = opts.continue_on_error;
    if (man.contains("source_extra_fields") && !man["source_extra_fields"].is_null()) {
        if (!man["source_extra_fields"].is_object()) {
            throw std::invalid_argument("manifest.json: source_extra_fields must be a JSON object");
        }
        for (const char* name : {"k", "engine", "nlf_mode", "neighbor_mode", "execution_purpose", "wall_timeout_seconds", "fault"}) {
            if (man["source_extra_fields"].contains(name)) {
                throw std::invalid_argument(std::string("Unsupported manifest execution override: ") + name);
            }
        }
        parse_exec_config_fields(
            man["source_extra_fields"], "manifest.source_extra_fields",
            common.continue_on_error, common.workload_max_work_set, common.workload_max_work
        );
    }

    // Load & verify codec.json BEFORE touching .graph / .update
    std::string codec_bytes;
    uint64_t codec_sz = 0;
    read_regular_file_bytes_and_sha256(
        codec_path, lim.max_metadata_bytes, opts,
        codec_bytes, common.provenance.codec_sha256, codec_sz
    );
    if (common.provenance.codec_sha256 != exp_codec_sha) {
        throw std::invalid_argument("codec.json SHA-256 mismatch against manifest file_sha256.codec_json");
    }
    json::Value cdoc = parse_json_strict_unique(codec_bytes, "codec.json");
    std::string().swap(codec_bytes);

    if (!cdoc.is_object()) {
        throw std::invalid_argument("codec.json: root must be JSON object");
    }
    for (const char* creq : {"codec_schema", "dataset_id", "codec_version", "numeric_preserved",
                             "data_vertex_mapping", "vertex_label_mapping", "edge_label_mapping"}) {
        if (!cdoc.contains(creq)) {
            throw std::invalid_argument(std::string("codec.json: missing required field '") + creq + "'");
        }
    }
    for (const auto& kv : cdoc.obj) {
        if (kv.first != "codec_schema" && kv.first != "dataset_id" && kv.first != "codec_version" &&
            kv.first != "numeric_preserved" && kv.first != "numeric_prefix_preserved" &&
            kv.first != "data_vertex_mapping" && kv.first != "vertex_label_mapping" &&
            kv.first != "edge_label_mapping" && kv.first != "parent_codec_sha256") {
            throw std::invalid_argument("codec.json: unknown field '" + kv.first + "'");
        }
    }
    if (!cdoc["codec_schema"].is_string() || cdoc["codec_schema"].as_string() != "rf40-codec-v1") {
        throw std::invalid_argument("codec.json: unsupported codec_schema");
    }
    if (!cdoc["dataset_id"].is_string() || cdoc["dataset_id"].as_string() != ds_id) {
        throw std::invalid_argument("codec.json dataset_id disagrees with manifest.json");
    }
    if (!cdoc["codec_version"].is_int() || cdoc["codec_version"].as_int() != m_cver) {
        throw std::invalid_argument("codec.json codec_version disagrees with manifest.json");
    }
    if (!cdoc["numeric_preserved"].is_bool()) {
        throw std::invalid_argument("codec.json: numeric_preserved must be boolean");
    }
    const bool num_pres = cdoc["numeric_preserved"].as_bool();
    if (cdoc.contains("numeric_prefix_preserved") && !cdoc["numeric_prefix_preserved"].is_bool()) {
        throw std::invalid_argument("codec.json: numeric_prefix_preserved must be boolean");
    }
    const bool has_parent = cdoc.contains("parent_codec_sha256") && !cdoc["parent_codec_sha256"].is_null();
    if (m_cver > 1 && !has_parent) {
        throw std::invalid_argument("codec.json: codec_version > 1 requires parent_codec_sha256");
    }
    if (has_parent && (!cdoc["parent_codec_sha256"].is_string()
                       || !is_lower_hex64(cdoc["parent_codec_sha256"].as_string()))) {
        throw std::invalid_argument("codec.json: invalid parent_codec_sha256");
    }

    if (is_registered) {
        if (!num_pres || !man.contains("preserve_numeric_codes") || !man["preserve_numeric_codes"].is_bool() || !man["preserve_numeric_codes"].as_bool()) {
            throw std::invalid_argument("Registered native dataset requires codec numeric_preserved=true and manifest preserve_numeric_codes=true");
        }
    }

    DecodedIdMap d_map = DecodedIdMap::parse(cdoc["data_vertex_mapping"], "codec.data_vertex_mapping");
    if (d_map.count > lim.max_vertices) throw NativeResourceLimitException("Data mapping exceeds max_vertices");
    if (!is_registered && d_map.kind == DecodedIdMap::Kind::RAW_IDENTITY_SPARSE) {
        throw std::invalid_argument("Encoded dataset mode cannot use raw_identity_sparse data_vertex_mapping");
    }

    std::unordered_map<int64_t, TypedLabel> base_v_map;
    std::unordered_set<TypedLabel> used_v_vals;
    parse_compact_label_table(cdoc["vertex_label_mapping"], "codec.vertex_label_mapping", num_pres, base_v_map, used_v_vals);

    std::unordered_map<int64_t, TypedLabel> base_e_map;
    std::unordered_set<TypedLabel> used_e_vals;
    parse_compact_label_table(cdoc["edge_label_mapping"], "codec.edge_label_mapping", num_pres, base_e_map, used_e_vals);

    // Prepare query-local merged label maps (do NOT pollute base_v_map / base_e_map!)
    std::unordered_map<int64_t, TypedLabel> q_v_map = base_v_map;
    std::unordered_set<TypedLabel> q_used_v = used_v_vals;
    std::unordered_map<int64_t, TypedLabel> q_e_map = base_e_map;
    std::unordered_set<TypedLabel> q_used_e = used_e_vals;
    if (man.contains("query_label_extensions") && !man["query_label_extensions"].is_null()) {
        const auto& qext = man["query_label_extensions"];
        if (!qext.is_object()) {
            throw std::invalid_argument("manifest.json: query_label_extensions must be a JSON object");
        }
        for (const auto& entry : qext.obj) {
            if (entry.first != "vertex" && entry.first != "edge") {
                throw std::invalid_argument("manifest.json: unknown query label extension namespace " + entry.first);
            }
        }
        if (qext.contains("vertex") && !qext["vertex"].is_null()) {
            parse_compact_label_table(qext["vertex"], "query_label_extensions.vertex", is_registered, q_v_map, q_used_v);
        }
        if (qext.contains("edge") && !qext["edge"].is_null()) {
            parse_compact_label_table(qext["edge"], "query_label_extensions.edge", is_registered, q_e_map, q_used_e);
        }
    }

    // Check query_vertex_mapping requirement (RF40-R2-F01)
    DecodedIdMap q_map;
    bool has_q_map = false;
    if (has_man_query) {
        if (!man.contains("query_vertex_mapping") || man["query_vertex_mapping"].is_null()) {
            throw std::invalid_argument("Managed manifest with query_graph_path must include non-null query_vertex_mapping");
        }
        q_map = DecodedIdMap::parse(man["query_vertex_mapping"], "manifest.query_vertex_mapping");
        if (q_map.count > lim.max_query_vertices) throw NativeResourceLimitException("Query mapping exceeds max_query_vertices");
        if (!is_registered && q_map.kind == DecodedIdMap::Kind::RAW_IDENTITY_SPARSE) {
            throw std::invalid_argument("Encoded dataset cannot use raw_identity_sparse query_vertex_mapping");
        }
        has_q_map = true;
    }

    // Provenance metadata
    common.provenance.input_format = is_registered ? "rf40_registered_native_dataset" : "rf40_dataset_manifest";
    common.provenance.manifest_schema = "rf40-dataset-manifest-v1";
    common.provenance.codec_schema = "rf40-codec-v1";
    common.provenance.storage_mode = storage_mode;
    common.provenance.dataset_id = ds_id;
    common.provenance.has_codec = true;
    common.provenance.has_manifest = true;
    common.provenance.numeric_preserved = num_pres;
    common.provenance.archival_layout_verified = false; // Runtime intentionally does not inspect archival layouts/

    // Intern all base labels cleanly upfront (preserving deterministic typed order under CANONICAL if requested)
    auto resolve_q_vlabel = [&](int64_t raw_lbl) -> TypedLabel {
        if (external_raw_query) return TypedLabel::from_int(raw_lbl);
        auto it = q_v_map.find(raw_lbl);
        if (it == q_v_map.end()) {
            throw std::invalid_argument("query.graph vertex label code " + std::to_string(raw_lbl) + " absent from codec/extensions");
        }
        return it->second;
    };
    auto resolve_q_elabel = [&](int64_t raw_lbl) -> TypedLabel {
        if (external_raw_query) return TypedLabel::from_int(raw_lbl);
        auto it = q_e_map.find(raw_lbl);
        if (it == q_e_map.end()) {
            throw std::invalid_argument("query.graph edge label code " + std::to_string(raw_lbl) + " absent from codec/extensions");
        }
        return it->second;
    };

    // 1. Parse & hash query.graph
    std::vector<int64_t> q_ext_vids;
    std::vector<TypedLabel> q_v_labels;
    struct ExtQEdge { int64_t u; int64_t v; TypedLabel label; };
    std::vector<ExtQEdge> q_ext_edges;
    std::unordered_set<int64_t> q_seen_text_vids;
    std::unordered_set<int64_t> q_seen_ext_vids;
    std::unordered_set<uint64_t> q_seen_edges;
    std::unordered_map<int64_t, uint32_t> q_text_to_tmp;
    uint64_t q_bytes = 0;

    parse_static_text_graph(
        query_path, "query.graph",
        lim.max_input_bytes, lim.max_line_bytes, lim.max_query_vertices, lim.max_edges, opts,
        common.provenance.query_graph_sha256, q_bytes,
        [&](int64_t vid, int64_t vlbl) {
            if (!q_seen_text_vids.insert(vid).second) {
                throw std::invalid_argument("query.graph: duplicate vertex ID " + std::to_string(vid));
            }
            int64_t ext_vid = vid;
            if (has_q_map) {
                if (!q_map.resolve_text_id(vid, ext_vid, is_registered)) {
                    throw std::invalid_argument("query.graph vertex ID " + std::to_string(vid) + " fails manifest query_vertex_mapping / identity invariant");
                }
            }
            if (!q_seen_ext_vids.insert(ext_vid).second) {
                throw std::invalid_argument("query.graph: non-injective external vertex ID after mapping");
            }
            q_text_to_tmp[vid] = static_cast<uint32_t>(q_ext_vids.size());
            q_ext_vids.push_back(ext_vid);
            q_v_labels.push_back(resolve_q_vlabel(vlbl));
        },
        [&](int64_t u, int64_t v, int64_t elbl) {
            auto iu = q_text_to_tmp.find(u);
            auto iv = q_text_to_tmp.find(v);
            if (iu == q_text_to_tmp.end() || iv == q_text_to_tmp.end()) {
                throw std::invalid_argument("query.graph: undeclared edge endpoint");
            }
            uint64_t ek = ApxAuthoritativeGraph::make_edge_key(iu->second, iv->second);
            if (!q_seen_edges.insert(ek).second) {
                throw std::invalid_argument("query.graph: duplicate undirected edge");
            }
            q_ext_edges.push_back({q_ext_vids[iu->second], q_ext_vids[iv->second], resolve_q_elabel(elbl)});
        }
    );
    if (!external_raw_query && common.provenance.query_graph_sha256 != exp_query_sha) {
        throw std::invalid_argument("query.graph SHA-256 mismatch against manifest");
    }
    if (has_q_map && q_seen_text_vids.size() != q_map.count) {
        throw std::invalid_argument("manifest query_vertex_mapping count disagrees with query.graph vertex count");
    }

    // Intern query metadata cleanly upfront (always safe, <= max_query_vertices)
    if (opts.ordering_policy == OrderingPolicy::CANONICAL) {
        std::vector<TypedLabel> all_vlbls;
        for (const auto& kv : base_v_map) all_vlbls.push_back(kv.second);
        for (const auto& lv : q_v_labels) all_vlbls.push_back(lv);
        std::sort(all_vlbls.begin(), all_vlbls.end());
        all_vlbls.erase(std::unique(all_vlbls.begin(), all_vlbls.end()), all_vlbls.end());
        for (const auto& l : all_vlbls) common.codec.intern_vertex_label(l);

        std::vector<TypedLabel> all_elbls;
        for (const auto& kv : base_e_map) all_elbls.push_back(kv.second);
        for (const auto& qe : q_ext_edges) all_elbls.push_back(qe.label);
        std::sort(all_elbls.begin(), all_elbls.end());
        all_elbls.erase(std::unique(all_elbls.begin(), all_elbls.end()), all_elbls.end());
        for (const auto& l : all_elbls) common.codec.intern_edge_label(l);

        std::vector<size_t> q_perm(q_ext_vids.size());
        for (size_t i = 0; i < q_perm.size(); ++i) q_perm[i] = i;
        std::sort(q_perm.begin(), q_perm.end(), [&](size_t a, size_t b) { return q_ext_vids[a] < q_ext_vids[b]; });
        for (size_t idx : q_perm) common.codec.intern_query_vertex(q_ext_vids[idx]);

        common.num_q_vertices = static_cast<uint32_t>(q_ext_vids.size());
        common.q_dense_vlabels.assign(common.num_q_vertices, 0);
        for (size_t i = 0; i < q_ext_vids.size(); ++i) {
            common.q_dense_vlabels[common.codec.get_query_vertex(q_ext_vids[i])] = common.codec.get_vertex_label_id(q_v_labels[i]);
        }
        std::sort(q_ext_edges.begin(), q_ext_edges.end(), [](const ExtQEdge& a, const ExtQEdge& b) {
            int64_t alo = std::min(a.u, a.v), ahi = std::max(a.u, a.v);
            int64_t blo = std::min(b.u, b.v), bhi = std::max(b.u, b.v);
            if (alo != blo) return alo < blo;
            return ahi < bhi;
        });
        for (const auto& qe : q_ext_edges) {
            common.q_dense_edges.push_back({
                common.codec.get_query_vertex(qe.u),
                common.codec.get_query_vertex(qe.v),
                common.codec.get_edge_label_id(qe.label)
            });
        }
    } else {
        for (size_t i = 0; i < q_ext_vids.size(); ++i) {
            common.codec.intern_query_vertex(q_ext_vids[i]);
            common.codec.intern_vertex_label(q_v_labels[i]);
        }
        common.num_q_vertices = static_cast<uint32_t>(q_ext_vids.size());
        common.q_dense_vlabels.assign(common.num_q_vertices, 0);
        for (size_t i = 0; i < q_ext_vids.size(); ++i) {
            common.q_dense_vlabels[i] = common.codec.get_vertex_label_id(q_v_labels[i]);
        }
        for (const auto& qe : q_ext_edges) {
            common.q_dense_edges.push_back({
                common.codec.get_query_vertex(qe.u),
                common.codec.get_query_vertex(qe.v),
                common.codec.intern_edge_label(qe.label)
            });
        }
    }

    // Lazy integer-code -> dense-internal-label-id caches for INPUT order (CANONICAL already interned above)
    std::unordered_map<int64_t, uint32_t> data_vcode_to_dense;
    std::unordered_map<int64_t, uint32_t> data_ecode_to_dense;
    if (opts.ordering_policy == OrderingPolicy::CANONICAL) {
        for (const auto& kv : base_v_map) {
            data_vcode_to_dense.emplace(kv.first, common.codec.intern_vertex_label(kv.second));
        }
        for (const auto& kv : base_e_map) {
            data_ecode_to_dense.emplace(kv.first, common.codec.intern_edge_label(kv.second));
        }
    }
    auto get_or_intern_data_vlabel = [&](int64_t code) -> uint32_t {
        auto cit = data_vcode_to_dense.find(code);
        if (cit != data_vcode_to_dense.end()) return cit->second;
        auto bit = base_v_map.find(code);
        if (bit == base_v_map.end()) {
            throw std::invalid_argument("data.graph vertex label code " + std::to_string(code) + " absent from base codec (query extensions cannot cover data)");
        }
        uint32_t dense = common.codec.intern_vertex_label(bit->second);
        data_vcode_to_dense.emplace(code, dense);
        return dense;
    };
    auto get_or_intern_data_elabel = [&](int64_t code) -> uint32_t {
        auto cit = data_ecode_to_dense.find(code);
        if (cit != data_ecode_to_dense.end()) return cit->second;
        auto bit = base_e_map.find(code);
        if (bit == base_e_map.end()) {
            throw std::invalid_argument("data.graph edge label code " + std::to_string(code) + " absent from base codec");
        }
        uint32_t dense = common.codec.intern_edge_label(bit->second);
        data_ecode_to_dense.emplace(code, dense);
        return dense;
    };

    // 2. Parse & hash data.graph in a single memory-lean pass
    uint64_t d_bytes = 0;
    uint64_t d_vert_count = 0;
    parse_static_text_graph(
        data_path, "data.graph",
        lim.max_input_bytes, lim.max_line_bytes, lim.max_vertices, lim.max_edges, opts,
        common.provenance.data_graph_sha256, d_bytes,
        [&](int64_t vid, int64_t vlbl) {
            int64_t ext_id = 0;
            if (!d_map.resolve_text_id(vid, ext_id, is_registered)) {
                throw std::invalid_argument("data.graph vertex ID " + std::to_string(vid) + " fails codec data_vertex_mapping / identity invariant");
            }
            if (common.codec.has_data_vertex(ext_id)) {
                throw std::invalid_argument("data.graph: duplicate data vertex (text ID " + std::to_string(vid) + ")");
            }
            uint32_t dlbl = get_or_intern_data_vlabel(vlbl);
            uint32_t du = common.codec.intern_data_vertex(ext_id);
            common.base_vertices.emplace_back(du, dlbl);
            ++d_vert_count;
        },
        [&](int64_t u, int64_t v, int64_t elbl) {
            int64_t ext_u = 0, ext_v = 0;
            if (!d_map.resolve_text_id(u, ext_u, is_registered) || !d_map.resolve_text_id(v, ext_v, is_registered)) {
                throw std::invalid_argument("data.graph: undeclared/unmapped edge endpoint");
            }
            if (!common.codec.has_data_vertex(ext_u) || !common.codec.has_data_vertex(ext_v)) {
                throw std::invalid_argument("data.graph: edge endpoint declared after edge or missing from data.graph");
            }
            uint32_t dlbl = get_or_intern_data_elabel(elbl);
            common.base_edges.emplace_back(
                common.codec.get_data_vertex(ext_u),
                common.codec.get_data_vertex(ext_v),
                dlbl
            );
        }
    );
    if (common.provenance.data_graph_sha256 != exp_data_sha) {
        throw std::invalid_argument("data.graph SHA-256 mismatch against manifest");
    }
    if (d_vert_count != d_map.count) {
        throw std::invalid_argument("codec data_vertex_mapping count disagrees with data.graph vertex count");
    }

    if (opts.ordering_policy == OrderingPolicy::CANONICAL) {
        canonicalize_compact_data_vertices_only(common.codec, common.base_vertices, common.base_edges);
    }

    // 3. Parse & hash stream.update strictly against base codec edge_labels
    uint64_t s_bytes = 0;
    parse_text_stream_updates(
        stream_path, lim.max_input_bytes, lim.max_line_bytes, lim.max_updates, opts,
        common.provenance.stream_sha256, s_bytes,
        [&](UpdateOp op, int64_t u, int64_t v, int64_t elbl) {
            int64_t ext_u = 0, ext_v = 0;
            if (!d_map.resolve_text_id(u, ext_u, is_registered) || !d_map.resolve_text_id(v, ext_v, is_registered)) {
                throw std::invalid_argument("stream.update endpoint absent from codec data_vertex_mapping");
            }
            auto eit = base_e_map.find(elbl);
            if (eit == base_e_map.end()) {
                throw std::invalid_argument("stream.update label code " + std::to_string(elbl) + " absent from base codec (query extensions cannot cover stream)");
            }
            CommonUpdateRecord rec;
            rec.op = op;
            rec.ext_u = ext_u;
            rec.ext_v = ext_v;
            rec.label = eit->second;
            common.updates.push_back(std::move(rec));
        }
    );
    if (common.provenance.stream_sha256 != exp_stream_sha) {
        throw std::invalid_argument("stream.update SHA-256 mismatch against manifest");
    }

    // 4. Verify declared manifest file_bytes, counts, and validation summary
    if (is_registered && (!man.contains("counts") || !man["counts"].is_object()
                          || !man.contains("file_bytes") || !man["file_bytes"].is_object())) {
        throw std::invalid_argument("Registered manifest requires counts and file_bytes objects");
    }
    if (is_registered) {
        const auto& counts = man["counts"];
        for (const char* key : {"data_vertices", "data_initial_edges", "stream_updates", "peak_data_edges"}) {
            if (!counts.contains(key) || !counts[key].is_int()) {
                throw std::invalid_argument(std::string("Missing registered integer count: ") + key);
            }
        }
        if (has_man_query && (!counts.contains("query_vertices") || !counts["query_vertices"].is_int()
                              || !counts.contains("lambda_q") || !counts["lambda_q"].is_int())) {
            throw std::invalid_argument("Missing registered query vertex count or lambda");
        }
        const auto& sizes = man["file_bytes"];
        if (!sizes.contains("data_graph") || !sizes["data_graph"].is_int()
            || !sizes.contains("stream_update") || !sizes["stream_update"].is_int()
            || (has_man_query && (!sizes.contains("query_graph") || !sizes["query_graph"].is_int()))) {
            throw std::invalid_argument("Missing registered file size");
        }
        if (!man.contains("native_profile") || !man["native_profile"].is_object()) {
            throw std::invalid_argument("Registered manifest requires native_profile");
        }
        const auto& profile = man["native_profile"];
        const bool expected_compatible = d_map.is_dense_identity() && (!has_man_query || q_map.is_dense_identity());
        if (!profile.contains("native_profile_compatible") || !profile["native_profile_compatible"].is_bool()
            || !profile.contains("violations") || !profile["violations"].is_array()
            || profile["native_profile_compatible"].as_bool() != expected_compatible
            || expected_compatible != profile["violations"].arr.empty()
            || std::any_of(profile["violations"].arr.begin(), profile["violations"].arr.end(),
                           [](const json::Value& violation) { return !violation.is_string(); })) {
            throw std::invalid_argument("Invalid registered native_profile metadata");
        }
    }
    if (man.contains("file_bytes")) {
        if (!man["file_bytes"].is_object()) throw std::invalid_argument("manifest.file_bytes must be an object");
        const auto& fb = man["file_bytes"];
        if (fb.contains("data_graph") && !fb["data_graph"].is_null()) {
            if (!fb["data_graph"].is_int() || static_cast<uint64_t>(fb["data_graph"].as_int()) != d_bytes) {
                throw std::invalid_argument("manifest file_bytes.data_graph disagrees with actual file size");
            }
        }
        if (fb.contains("stream_update") && !fb["stream_update"].is_null()) {
            if (!fb["stream_update"].is_int() || static_cast<uint64_t>(fb["stream_update"].as_int()) != s_bytes) {
                throw std::invalid_argument("manifest file_bytes.stream_update disagrees with actual file size");
            }
        }
        if (has_man_query && fb.contains("query_graph") && !fb["query_graph"].is_null()) {
            if (!fb["query_graph"].is_int() || static_cast<uint64_t>(fb["query_graph"].as_int()) != q_bytes) {
                throw std::invalid_argument("manifest file_bytes.query_graph disagrees with actual file size");
            }
        }
    }

    if (man.contains("counts") && !man["counts"].is_null()) {
        const auto& cnt = man["counts"];
        if (!cnt.is_object()) throw std::invalid_argument("manifest.counts must be JSON object");
        auto check_cnt = [&](const char* key, uint64_t actual) {
            if (cnt.contains(key) && !cnt[key].is_null()) {
                if (!cnt[key].is_int() || cnt[key].as_int() < 0 || static_cast<uint64_t>(cnt[key].as_int()) != actual) {
                    throw std::invalid_argument(std::string("manifest counts.") + key + " disagrees with parsed files");
                }
            }
        };
        check_cnt("data_vertices", common.base_vertices.size());
        check_cnt("data_initial_edges", common.base_edges.size());
        check_cnt("stream_updates", common.updates.size());
        if (has_man_query) {
            check_cnt("query_vertices", common.num_q_vertices);
            check_cnt("query_edges", common.q_dense_edges.size());
            if (cnt.contains("lambda_q") && !cnt["lambda_q"].is_null()) {
                common.provenance.expected_lambda = parse_strict_uint32_k(cnt["lambda_q"], "manifest counts.lambda_q");
                common.provenance.has_expected_lambda = true;
            }
        }
        if (cnt.contains("peak_data_edges") && !cnt["peak_data_edges"].is_null()) {
            if (!cnt["peak_data_edges"].is_int() || cnt["peak_data_edges"].as_int() < 0) {
                throw std::invalid_argument("manifest counts.peak_data_edges invalid");
            }
            common.provenance.has_expected_peak_edges = true;
            common.provenance.expected_peak_edges = static_cast<uint64_t>(cnt["peak_data_edges"].as_int());
        }
    }

    if (man.contains("validation")) {
        if (!man["validation"].is_object()) throw std::invalid_argument("manifest.validation must be an object");
        const auto& val = man["validation"];
        if (val.contains("updates") && (!val["updates"].is_int() || static_cast<uint64_t>(val["updates"].as_int()) != common.updates.size())) {
            throw std::invalid_argument("manifest validation.updates disagrees with stream.update count");
        }
        if (has_man_query && val.contains("lambda_q") && !val["lambda_q"].is_null()) {
            const auto lambda = parse_strict_uint32_k(val["lambda_q"], "manifest validation.lambda_q");
            if (common.provenance.has_expected_lambda && common.provenance.expected_lambda != lambda) {
                throw std::invalid_argument("Conflicting manifest lambda declarations");
            }
            common.provenance.expected_lambda = lambda;
            common.provenance.has_expected_lambda = true;
        }
        if (val.contains("peak_data_edges") && !val["peak_data_edges"].is_null()) {
            if (!val["peak_data_edges"].is_int() || val["peak_data_edges"].as_int() < 0) {
                throw std::invalid_argument("manifest validation.peak_data_edges invalid");
            }
            const auto peak = static_cast<uint64_t>(val["peak_data_edges"].as_int());
            if (common.provenance.has_expected_peak_edges && common.provenance.expected_peak_edges != peak) {
                throw std::invalid_argument("Conflicting manifest peak edge declarations");
            }
            common.provenance.expected_peak_edges = peak;
            common.provenance.has_expected_peak_edges = true;
        }
    }

    const auto peak = compute_simulated_peak_edges(common, lim.max_edges);
    if (common.provenance.has_expected_peak_edges && peak != common.provenance.expected_peak_edges) {
        throw std::invalid_argument("Simulated peak_data_edges disagrees with manifest");
    }
    common.provenance.peak_edges_checked = true;

    return common;
}

CommonWorkloadInput load_common_workload_input(const HarnessOptions& opts) {
    InputMode mode = resolve_and_validate_input_mode(opts);
    switch (mode) {
        case InputMode::LEGACY_JSON:
            break;
        case InputMode::RAW_TEXT:
            return load_raw_text_workload(opts);
        case InputMode::MANIFEST:
            return load_manifest_workload(opts);
        case InputMode::UNSPECIFIED:
            break;
    }
    throw NativeCliConflictException("Unable to determine input mode");
}

} // namespace rapidflow_apx
