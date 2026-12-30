// SPDX-License-Identifier: Apache-2.0
// Native streaming acquisition. Never interpret bytes as observations here.
#include "core/sha256.hpp"

#include <algorithm>
#include <array>
#include <cerrno>
#include <charconv>
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <curl/curl.h>
#include <deque>
#include <fcntl.h>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <map>
#include <memory>
#include <openssl/rand.h>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>

namespace fs = std::filesystem;
using terramind::Sha256Hasher;
using U64 = std::uint64_t;

static std::runtime_error sys_error(const std::string& what) {
    return std::runtime_error(what + ": " + std::strerror(errno));
}

class Fd {
    int fd_ = -1;

  public:
    explicit Fd(int fd) : fd_(fd) {
        if (fd < 0)
            throw sys_error("open");
    }
    ~Fd() {
        if (fd_ >= 0)
            ::close(fd_);
    }
    Fd(const Fd&) = delete;
    Fd& operator=(const Fd&) = delete;
    int get() const {
        return fd_;
    }
    void sync() const {
        if (::fsync(fd_) != 0)
            throw sys_error("fsync");
    }
};

static void sync_dir(const fs::path& path) {
    Fd dir(::open(path.c_str(), O_RDONLY | O_DIRECTORY | O_CLOEXEC));
    dir.sync();
}

static void make_dir(const fs::path& path) {
    if (fs::exists(path)) {
        if (!fs::is_directory(path) || fs::is_symlink(path))
            throw std::runtime_error("Invalid Vault directory");
        return;
    }
    fs::create_directories(path);
    sync_dir(path);
    if (!path.parent_path().empty())
        sync_dir(path.parent_path());
}

static std::string random_id() {
    std::array<unsigned char, 16> bytes{};
    if (RAND_bytes(bytes.data(), bytes.size()) != 1)
        throw std::runtime_error("Random ID failed");
    std::ostringstream out;
    for (auto b : bytes)
        out << std::hex << std::setw(2) << std::setfill('0') << int(b);
    return out.str();
}

static std::string utc_now() {
    const auto now = std::chrono::system_clock::to_time_t(std::chrono::system_clock::now());
    std::tm t{};
    if (!gmtime_r(&now, &t))
        throw std::runtime_error("UTC conversion failed");
    char buf[32];
    if (!std::strftime(buf, sizeof(buf), "%Y-%m-%dT%H:%M:%SZ", &t))
        throw std::runtime_error("UTC formatting failed");
    return buf;
}

// Metadata is ASCII-only in this first CLI, so JSON encoding is unambiguous.
static std::string quote(const std::string& value) {
    std::string out = "\"";
    for (unsigned char c : value) {
        if (c < 0x20 || c > 0x7e)
            throw std::runtime_error("Metadata must be printable ASCII");
        if (c == '"' || c == '\\')
            out += '\\';
        out += char(c);
    }
    return out + "\"";
}

static U64 positive(const std::string& s) {
    U64 v = 0;
    auto [p, ec] = std::from_chars(s.data(), s.data() + s.size(), v);
    if (ec != std::errc{} || p != s.data() + s.size() || !v ||
        v > U64(std::numeric_limits<std::int64_t>::max()))
        throw std::runtime_error("Expected bounded positive integer");
    return v;
}

struct Options {
    fs::path root = ".terramind-vault";
    U64 quota = 10ull * 1024 * 1024 * 1024, max_bytes = 128ull * 1024 * 1024;
    int parallel = 4, per_host = 2;
    bool batch_stdin = false;
    std::string provider, version, format, rights, level, expected, ca, resume_id;
    std::vector<std::pair<bool, std::string>> inputs;
};

struct CurlGlobal {
    CurlGlobal() {
        if (curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK)
            throw std::runtime_error("curl init");
    }
    ~CurlGlobal() {
        curl_global_cleanup();
    }
};
struct UrlDeleter {
    void operator()(CURLU* p) const {
        curl_url_cleanup(p);
    }
};
static std::string check_url(const std::string& value) {
    std::unique_ptr<CURLU, UrlDeleter> url(curl_url());
    if (!url || curl_url_set(url.get(), CURLUPART_URL, value.c_str(), 0) != CURLUE_OK)
        throw std::runtime_error("Malformed URL");
    char* scheme = nullptr;
    if (curl_url_get(url.get(), CURLUPART_SCHEME, &scheme, 0) != CURLUE_OK)
        throw std::runtime_error("URL scheme required");
    std::string protocol(scheme);
    curl_free(scheme);
    if (protocol != "https")
        throw std::runtime_error("HTTPS required");
    for (auto part : {CURLUPART_USER, CURLUPART_PASSWORD, CURLUPART_FRAGMENT}) {
        char* result = nullptr;
        if (curl_url_get(url.get(), part, &result, 0) == CURLUE_OK) {
            curl_free(result);
            throw std::runtime_error("Credentials and fragments not allowed in acquisition URLs");
        }
    }
    char* raw_host = nullptr;
    if (curl_url_get(url.get(), CURLUPART_HOST, &raw_host, 0) != CURLUE_OK)
        throw std::runtime_error("URL host required");
    std::string host(raw_host);
    curl_free(raw_host);
    for (char& c : host)
        if (c >= 'A' && c <= 'Z')
            c += 'a' - 'A';
    return host;
}

class Vault {
    fs::path root_, stage_, resume_;
    std::unique_ptr<Fd> lock_;
    U64 quota_, used_ = 0;
    void account(U64 n) {
        if (n > quota_ - used_)
            throw std::runtime_error("Vault byte quota exceeded");
        used_ += n;
    }

  public:
    explicit Vault(const Options& cfg)
        : root_(fs::absolute(cfg.root)), stage_(root_ / "harvester-staging"),
          resume_(root_ / "harvester-resume"), quota_(cfg.quota) {
        make_dir(root_);
        lock_ = std::make_unique<Fd>(::open((root_ / ".writer.lock").c_str(),
                                            O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0600));
        if (flock(lock_->get(), LOCK_EX | LOCK_NB) != 0)
            throw std::runtime_error("Vault already has a writer");
        make_dir(stage_);
        make_dir(resume_);
        // Discard transient staging only. Verified resumable checkpoints live elsewhere.
        for (const auto& entry : fs::directory_iterator(stage_)) {
            if (!entry.is_regular_file() || entry.is_symlink() ||
                !entry.path().filename().string().starts_with("part-"))
                throw std::runtime_error("Unexpected entry in staging directory");
            fs::remove(entry.path());
        }
        sync_dir(stage_);
        for (const auto& entry : fs::recursive_directory_iterator(root_)) {
            if (entry.is_symlink())
                throw std::runtime_error("Symlinks not supported inside Vault");
            if (entry.is_regular_file())
                account(entry.file_size());
        }
    }

    fs::path temporary() const {
        return stage_ / ("part-" + random_id());
    }
    void reserve(U64 n) {
        account(n);
    }
    void release(U64 n) {
        used_ -= n;
    }
    fs::path resume_path(const std::string& id, const std::string& suffix) const {
        return resume_ / (id + suffix);
    }
    void remove_counted(const fs::path& path) {
        if (!fs::exists(path))
            return;
        if (!fs::is_regular_file(path) || fs::is_symlink(path))
            throw std::runtime_error("Invalid native checkpoint file");
        auto size = fs::file_size(path);
        if (!fs::remove(path))
            throw std::runtime_error("Checkpoint cleanup failed");
        release(size);
        sync_dir(path.parent_path());
    }
    void truncate_counted(const fs::path& path, U64 size) {
        auto previous = fs::file_size(path);
        if (size > previous || fs::hard_link_count(path) != 1)
            throw std::runtime_error("Unsafe checkpoint truncation");
        if (::chmod(path.c_str(), 0600) != 0)
            throw sys_error("chmod partial");
        fs::resize_file(path, size);
        release(previous - size);
    }
    // Atomic replacement of a small durable checkpoint, with both versions charged to quota.
    void replace_checkpoint(const fs::path& target, const std::string& payload) {
        const auto temp = temporary();
        const auto old = fs::exists(target) ? fs::file_size(target) : 0;
        reserve(payload.size());
        bool renamed = false;
        try {
            Fd fd(::open(temp.c_str(), O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600));
            size_t pos = 0;
            while (pos < payload.size()) {
                auto n = ::write(fd.get(), payload.data() + pos, payload.size() - pos);
                if (n < 0 && errno == EINTR)
                    continue;
                if (n <= 0)
                    throw sys_error("Write checkpoint");
                pos += size_t(n);
            }
            fd.sync();
            fs::rename(temp, target);
            renamed = true;
            release(old);
            sync_dir(target.parent_path());
            sync_dir(temp.parent_path());
        } catch (...) {
            if (!renamed) {
                std::error_code ec;
                fs::remove(temp, ec);
                if (!ec)
                    release(payload.size());
            }
            throw;
        }
    }

    std::string publish(const fs::path& temp, const std::string& kind, const std::string& digest,
                        U64 size) {
        auto base = root_ / kind;
        make_dir(base);
        auto folder = base / digest.substr(0, 2);
        make_dir(folder);
        auto path = folder / digest.substr(2);
        bool duplicate = false;
        if (::link(temp.c_str(), path.c_str()) != 0) {
            if (errno != EEXIST)
                throw sys_error("Atomic publication");
            if (fs::is_symlink(path) || !fs::is_regular_file(path) || fs::file_size(path) != size ||
                Sha256Hasher::hash_file(path) != digest)
                throw std::runtime_error("Existing Vault object failed integrity verification");
            duplicate = true;
        }
        sync_dir(folder);
        // A crash between link and staging cleanup leaves only a complete object.
        fs::remove(temp);
        if (duplicate)
            release(size);
        sync_dir(temp.parent_path());
        return digest;
    }
};

class Stage {
    Vault& vault_;
    fs::path path_;
    Fd fd_;
    U64 bytes_ = 0;
    bool published_ = false, keep_ = false;
    std::unique_ptr<Sha256Hasher> prefix_hash_;

  public:
    explicit Stage(Vault& vault, const fs::path& persistent_path = {}, U64 initial = 0)
        : vault_(vault), path_(persistent_path.empty() ? vault.temporary() : persistent_path),
          fd_(::open(path_.c_str(),
                     O_WRONLY | O_NOFOLLOW | O_CLOEXEC | (initial ? O_APPEND : O_CREAT | O_EXCL),
                     0600)),
          bytes_(initial), keep_(initial != 0) {
        if (!persistent_path.empty()) {
            prefix_hash_ = std::make_unique<Sha256Hasher>();
            if (initial) {
                std::ifstream in(path_, std::ios::binary);
                std::array<char, 65536> buf{};
                U64 read = 0;
                while (in.read(buf.data(), buf.size()) || in.gcount()) {
                    read += U64(in.gcount());
                    prefix_hash_->update(buf.data(), size_t(in.gcount()));
                }
                if (!in.eof() || in.bad() || read != initial)
                    throw std::runtime_error("Partial read mismatch");
            }
        }
    }
    ~Stage() {
        if (!published_ && !keep_) {
            std::error_code ec;
            if (fs::remove(path_, ec))
                vault_.release(bytes_);
        }
    }
    U64 size() const {
        return bytes_;
    }
    void preserve(bool value) {
        keep_ = value;
    }
    std::string checkpoint_digest() const {
        fd_.sync();
        return prefix_hash_->snapshot_hex();
    }
    void append(const char* data, size_t n, U64 max) {
        if (n > max - bytes_)
            throw std::runtime_error("Acquisition byte limit exceeded");
        vault_.reserve(n);
        // Reserve the whole chunk before writing. If the write fails, discard the stage.
        bytes_ += n;
        while (n) {
            const auto result = ::write(fd_.get(), data, n);
            if (result < 0 && errno == EINTR)
                continue;
            if (result <= 0)
                throw sys_error("Write");
            if (prefix_hash_)
                prefix_hash_->update(data, size_t(result));
            data += result;
            n -= static_cast<size_t>(result);
        }
    }
    std::string seal(const std::string& expect = "") {
        if (fchmod(fd_.get(), 0444) != 0)
            throw sys_error("chmod");
        fd_.sync();
        int64_t disk_size = 0;
        auto digest = Sha256Hasher::hash_file(path_, &disk_size);
        if (disk_size < 0 || U64(disk_size) != bytes_ || (!expect.empty() && expect != digest))
            throw std::runtime_error("Acquisition size or checksum mismatch");
        return digest;
    }
    std::string commit_sealed(const std::string& kind, const std::string& digest) {
        vault_.publish(path_, kind, digest, bytes_);
        published_ = true;
        return digest;
    }
};

// HTTP strong ETag only; weak validators and unbounded or missing lengths restart from zero.
static bool strong_etag(const std::string& etag) {
    return etag.size() >= 2 && etag.front() == '"' && etag.back() == '"' &&
           std::all_of(etag.begin() + 1, etag.end() - 1,
                       [](unsigned char c) { return c >= 0x21 && c <= 0x7e && c != '"'; });
}

struct ResumeCheckpoint {
    std::string spec, etag, digest, started;
    U64 total = 0, offset = 0;
};

static std::string request_identity(const Options& cfg, const std::string& source) {
    std::string value;
    for (const auto& s : {source, cfg.provider, cfg.version, cfg.format, cfg.rights, cfg.level,
                          cfg.expected, std::to_string(cfg.max_bytes)}) {
        value += std::to_string(s.size()) + ":" + s;
    }
    return Sha256Hasher::hash_bytes(value.data(), value.size());
}

static void discard_resume(Vault& vault, const std::string& id) {
    vault.remove_counted(vault.resume_path(id, ".meta"));
    vault.remove_counted(vault.resume_path(id, ".part"));
}

static ResumeCheckpoint load_resume(Vault& vault, const Options& cfg, const std::string& source) {
    const auto meta = vault.resume_path(cfg.resume_id, ".meta"),
               part = vault.resume_path(cfg.resume_id, ".part");
    ResumeCheckpoint r;
    const auto expected = request_identity(cfg, source);
    if (fs::exists(meta) && fs::exists(part) && fs::file_size(meta) <= 8192) {
        std::ifstream in(meta);
        std::string total, offset, extra;
        if (std::getline(in, r.spec) && std::getline(in, r.etag) && std::getline(in, total) &&
            std::getline(in, offset) && std::getline(in, r.digest) && std::getline(in, r.started) &&
            !std::getline(in, extra)) {
            if (r.spec != expected)
                throw std::runtime_error("Resume ID belongs to a different request");
            try {
                r.total = positive(total);
                r.offset = positive(offset);
                if (strong_etag(r.etag) && r.offset < r.total && r.total <= cfg.max_bytes &&
                    terramind::is_valid_sha256_hex(r.digest) && r.started.size() == 20 &&
                    fs::hard_link_count(part) == 1 && fs::file_size(part) >= r.offset) {
                    vault.truncate_counted(part, r.offset);
                    if (Sha256Hasher::hash_file(part) == r.digest)
                        return r;
                }
            } catch (const std::exception&) {
                // A corrupted checkpoint is never trusted; restart the acquisition.
            }
        }
    }
    discard_resume(vault, cfg.resume_id);
    return ResumeCheckpoint{expected, "", "", utc_now(), 0, 0};
}

struct Transfer {
    const Options& cfg;
    Vault& vault;
    std::string source, origin, started, id, error, etag, last_modified, content_type,
        content_range, retry_after;
    U64 content_length = 0, resumed_from = 0;
    bool validated = false, retry_full = false, invalid_resume = false;
    ResumeCheckpoint* checkpoint = nullptr;
    Stage raw;
    CURL* easy = nullptr;
    curl_slist* request_headers = nullptr;
    std::string range;
    Transfer(const Options& cfg_, Vault& vault_, std::string source_, std::string origin_,
             ResumeCheckpoint* cp = nullptr)
        : cfg(cfg_), vault(vault_), source(std::move(source_)), origin(std::move(origin_)),
          started(cp ? cp->started : utc_now()), id(cp ? cfg.resume_id : random_id()),
          resumed_from(cp ? cp->offset : 0), checkpoint(cp),
          raw(vault, cp ? vault.resume_path(cfg.resume_id, ".part") : fs::path{}, resumed_from) {}
    ~Transfer() {
        if (easy)
            curl_easy_cleanup(easy);
        if (request_headers)
            curl_slist_free_all(request_headers);
    }

    void save_checkpoint(bool force = false) {
        if (!checkpoint || !validated || !strong_etag(checkpoint->etag) || !checkpoint->total ||
            raw.size() >= checkpoint->total || raw.size() <= checkpoint->offset ||
            (!force && raw.size() - checkpoint->offset < 1024 * 1024))
            return;
        auto digest = raw.checkpoint_digest();
        std::string payload = checkpoint->spec + "\n" + checkpoint->etag + "\n" +
                              std::to_string(checkpoint->total) + "\n" +
                              std::to_string(raw.size()) + "\n" + digest + "\n" + started + "\n";
        vault.replace_checkpoint(vault.resume_path(cfg.resume_id, ".meta"), payload);
        checkpoint->offset = raw.size();
        checkpoint->digest = digest;
        raw.preserve(true);
    }

    std::string finish() {
        if (!raw.size())
            throw std::runtime_error("Empty acquisition rejected");
        if (checkpoint && checkpoint->total && raw.size() != checkpoint->total)
            throw std::runtime_error("Final resumed byte count mismatch");
        auto digest = raw.seal(cfg.expected);
        // A separate content-addressed manifest for every acquisition, including deduplicated
        // bytes.
        std::map<std::string, std::string> fields{
            {"acquired_at", quote(utc_now())},
            {"acquisition_id", quote(id)},
            {"byte_size", std::to_string(raw.size())},
            {"content_type", quote(content_type)},
            {"dataset_version", quote(cfg.version)},
            {"etag", quote(etag)},
            {"expected_sha256", cfg.expected.empty() ? "null" : quote(cfg.expected)},
            {"format", quote(cfg.format)},
            {"last_modified", quote(last_modified)},
            {"metadata_origin", quote("operator_supplied")},
            {"origin", quote(origin)},
            {"processing_level", quote(cfg.level)},
            {"provider", quote(cfg.provider)},
            {"rights", quote(cfg.rights)},
            {"schema", quote("terramind.acquisition.v1")},
            {"sha256", quote(digest)},
            {"source_uri", quote(source)},
            {"started_at", quote(started)}};
        if (checkpoint)
            fields["resumed_from_bytes"] = std::to_string(resumed_from);
        std::string json = "{";
        for (auto& [key, value] : fields) {
            if (json.size() > 1)
                json += ',';
            json += quote(key) + ":" + value;
        }
        json += "}\n";
        Stage record(vault);
        record.append(json.data(), json.size(), 65536);
        auto manifest_digest = record.seal();
        raw.commit_sealed("objects", digest);
        return record.commit_sealed("manifests", manifest_digest);
    }
};

static size_t body(char* ptr, size_t size, size_t n, void* data) noexcept {
    auto& t = *static_cast<Transfer*>(data);
    if (size && n > std::numeric_limits<size_t>::max() / size)
        return 0;
    size_t bytes = size * n;
    try {
        long status = 0;
        curl_easy_getinfo(t.easy, CURLINFO_RESPONSE_CODE, &status);
        if (!t.validated) {
            if (t.resumed_from) {
                if (status == 200) {
                    t.retry_full = true;
                    t.error = "Server declined range; restart from zero";
                    return 0;
                }
                auto& cp = *t.checkpoint;
                const auto expected = "bytes " + std::to_string(t.resumed_from) + "-" +
                                      std::to_string(cp.total - 1) + "/" + std::to_string(cp.total);
                if (status != 206 || t.etag != cp.etag || t.content_range != expected ||
                    t.content_length != cp.total - t.resumed_from) {
                    if (status == 206 || status == 416)
                        t.invalid_resume = true;
                    t.error = "Verified Content-Range, strong ETag and length required";
                    return 0;
                }
            } else {
                if (status != 200 || !t.content_range.empty()) {
                    t.error = "Only complete HTTP 200 responses accepted";
                    return 0;
                }
                if (t.checkpoint && t.content_length > 0 && t.content_length <= t.cfg.max_bytes &&
                    strong_etag(t.etag)) {
                    t.checkpoint->total = t.content_length;
                    t.checkpoint->etag = t.etag;
                }
            }
            t.validated = true;
        }
        const auto max =
            t.checkpoint && t.checkpoint->total ? t.checkpoint->total : t.cfg.max_bytes;
        t.raw.append(ptr, bytes, max);
        t.save_checkpoint();
        return bytes;
    } catch (const std::exception& e) {
        t.error = e.what();
        return 0;
    } catch (...) {
        return 0;
    }
}

static size_t header(char* ptr, size_t size, size_t n, void* data) noexcept {
    auto& t = *static_cast<Transfer*>(data);
    if (size && n > std::numeric_limits<size_t>::max() / size)
        return 0;
    const auto bytes = size * n;
    try {
        std::string s(ptr, bytes);
        if (s.starts_with("HTTP/")) {
            t.etag.clear();
            t.last_modified.clear();
            t.content_type.clear();
            t.content_range.clear();
            t.retry_after.clear();
            t.content_length = 0;
        }
        auto colon = s.find(':');
        if (colon != std::string::npos) {
            auto key = s.substr(0, colon);
            for (char& c : key)
                if (c >= 'A' && c <= 'Z')
                    c += 'a' - 'A';
            auto value = s.substr(colon + 1);
            auto first = value.find_first_not_of(" \t\r\n");
            auto last = value.find_last_not_of(" \t\r\n");
            value = first == std::string::npos ? "" : value.substr(first, last - first + 1);
            if (value.size() > 2048) {
                t.error = "Oversized metadata header";
                return 0;
            }
            if (key == "etag") {
                if (!t.etag.empty() && t.etag != value)
                    throw std::runtime_error("Conflicting ETag");
                t.etag = value;
            } else if (key == "last-modified")
                t.last_modified = value;
            else if (key == "content-type")
                t.content_type = value;
            else if (key == "retry-after")
                t.retry_after = value;
            else if (key == "content-encoding" && !value.empty() && value != "identity") {
                t.error = "Non-identity content encoding rejected";
                return 0;
            } else if (key == "content-range") {
                if (!t.resumed_from || !t.content_range.empty()) {
                    t.error = "Unexpected partial response";
                    return 0;
                }
                t.content_range = value;
            } else if (key == "content-length") {
                auto len = value == "0" ? 0 : positive(value);
                if (t.content_length && t.content_length != len)
                    throw std::runtime_error("Conflicting Content-Length");
                t.content_length = len;
            }
        }
        return bytes;
    } catch (...) {
        return 0;
    }
}

static void curl_check(CURLcode r) {
    if (r != CURLE_OK)
        throw std::runtime_error(curl_easy_strerror(r));
}
static void multi_check(CURLMcode r) {
    if (r != CURLM_OK)
        throw std::runtime_error(curl_multi_strerror(r));
}
// Credentials are injected locally through environment variables, never queued,
// written into URLs, printed, or forwarded to a redirected origin.
static std::string request_authority(const std::string& url) {
    std::string host = check_url(url);
    std::unique_ptr<CURLU, UrlDeleter> parsed(curl_url());
    if (!parsed || curl_url_set(parsed.get(), CURLUPART_URL, url.c_str(), 0) != CURLUE_OK)
        throw std::runtime_error("Invalid URL authority");
    char* port = nullptr;
    if (curl_url_get(parsed.get(), CURLUPART_PORT, &port, 0) == CURLUE_OK) {
        std::string p(port);
        curl_free(port);
        if (p != "443")
            host += ":" + p;
    }
    return host;
}
static void append_header(Transfer& t, const std::string& value) {
    auto* updated = curl_slist_append(t.request_headers, value.c_str());
    if (!updated)
        throw std::runtime_error("Cannot allocate request header");
    t.request_headers = updated;
}
static void apply_source_auth(Transfer& t) {
    const auto authority = request_authority(t.source);
    const char* token = nullptr;
    if (t.cfg.provider == "Copernicus-CDSE" && authority == "download.dataspace.copernicus.eu") {
        token = std::getenv("TERRAMIND_CDSE_TOKEN");
        if (!token || !*token)
            throw std::runtime_error("CDSE product download requires TERRAMIND_CDSE_TOKEN");
    } else if (t.cfg.provider == "NASA-CMR") {
        const char* configured = std::getenv("TERRAMIND_NASA_TOKEN_HOST");
        const char* value = std::getenv("TERRAMIND_NASA_TOKEN");
        if (value && *value && (!configured || !*configured))
            throw std::runtime_error("NASA bearer token needs an exact TERRAMIND_NASA_TOKEN_HOST");
        if (configured && authority == configured)
            token = value;
    }
    if (token && *token) {
        std::string secret(token);
        if (secret.size() > 8192 || !std::all_of(secret.begin(), secret.end(), [](unsigned char c) {
                return c >= 0x21 && c <= 0x7e;
            }))
            throw std::runtime_error("Invalid bearer token format");
        append_header(t, "Authorization: Bearer " + secret);
    }
}

static void set_up(Transfer& t) {
    check_url(t.source);
    t.easy = curl_easy_init();
    if (!t.easy)
        throw std::runtime_error("curl easy init");
#define SET(opt, val) curl_check(curl_easy_setopt(t.easy, opt, val))
    SET(CURLOPT_URL, t.source.c_str());
    SET(CURLOPT_PROTOCOLS_STR, "https");
    SET(CURLOPT_FOLLOWLOCATION, 0L);
    SET(CURLOPT_SSL_VERIFYPEER, 1L);
    SET(CURLOPT_SSL_VERIFYHOST, 2L);
    if (!t.cfg.ca.empty())
        SET(CURLOPT_CAINFO, t.cfg.ca.c_str());
    SET(CURLOPT_CONNECTTIMEOUT, 15L);
    SET(CURLOPT_TIMEOUT, 300L);
    SET(CURLOPT_LOW_SPEED_LIMIT, 1L);
    SET(CURLOPT_LOW_SPEED_TIME, 60L);
    SET(CURLOPT_NOSIGNAL, 1L);
    SET(CURLOPT_MAXFILESIZE_LARGE, static_cast<curl_off_t>(t.cfg.max_bytes));
    SET(CURLOPT_ACCEPT_ENCODING, "identity");
    SET(CURLOPT_HTTP_CONTENT_DECODING, 0L);
    SET(CURLOPT_USERAGENT, "TerraMind-Harvester/0.3");
    SET(CURLOPT_WRITEFUNCTION, body);
    SET(CURLOPT_WRITEDATA, &t);
    SET(CURLOPT_HEADERFUNCTION, header);
    SET(CURLOPT_HEADERDATA, &t);
    if (t.resumed_from) {
        t.range = std::to_string(t.resumed_from) + "-";
        SET(CURLOPT_RANGE, t.range.c_str());
        const auto condition = "If-Range: " + t.checkpoint->etag;
        append_header(t, condition);
    }
    apply_source_auth(t);
    if (t.request_headers)
        SET(CURLOPT_HTTPHEADER, t.request_headers);
#undef SET
}

static int acquire_resumable(const Options& cfg, Vault& vault) {
    const auto& source = cfg.inputs.front().second;
    for (int attempt = 0; attempt < 2; ++attempt) {
        auto cp = load_resume(vault, cfg, source);
        bool fallback = false, invalid = false;
        std::string finish_error;
        {
            Transfer t(cfg, vault, source, "https", &cp);
            set_up(t);
            auto result = curl_easy_perform(t.easy);
            long status = 0;
            curl_easy_getinfo(t.easy, CURLINFO_RESPONSE_CODE, &status);
            if (result == CURLE_OK && t.validated && (status == 200 || status == 206) &&
                t.error.empty()) {
                try {
                    auto address = t.finish();
                    vault.remove_counted(vault.resume_path(cfg.resume_id, ".meta"));
                    std::cout << address << std::endl;
                    return 0;
                } catch (const std::exception& e) {
                    // A complete transfer failing final integrity/publication must
                    // not preserve a suspect prefix for repeated retries.
                    finish_error = e.what();
                    t.invalid_resume = true;
                }
            }
            fallback = t.retry_full || (t.resumed_from && (status == 200 || status == 416));
            invalid = t.invalid_resume;
            if (!fallback && !invalid && t.validated && t.error.empty())
                t.save_checkpoint(true);
            if (!fallback && !invalid) {
                std::cerr << "Resumable acquisition incomplete: "
                          << (t.error.empty() ? "HTTP " + std::to_string(status) + " / " +
                                                    curl_easy_strerror(result)
                                              : t.error)
                          << '\n';
                return 1;
            }
            // Destroy transfer and close handles before removing the old checkpoint.
            t.raw.preserve(true);
        }
        discard_resume(vault, cfg.resume_id);
        if (invalid && !fallback)
            throw std::runtime_error(finish_error.empty()
                                         ? "Invalid range response; checkpoint discarded"
                                         : finish_error);
    }
    throw std::runtime_error("Server did not provide a complete acquisition");
}

// The durable control plane supplies one immutable request per line. All payload
// writes share the same native Vault/quota and the same libcurl multi event loop.
// ASCII TSV is bounded and unambiguous; secrets are never passed in this format.
struct BatchJob {
    Options cfg;
    std::string host;
    ResumeCheckpoint cp;
    std::unique_ptr<Transfer> transfer;
    unsigned restarts = 0;
};

static bool valid_job_id(const std::string& id) {
    return id.size() == 32 && std::all_of(id.begin(), id.end(), [](char c) {
               return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
           });
}

static std::vector<std::unique_ptr<BatchJob>> read_batch(const Options& common) {
    std::vector<std::unique_ptr<BatchJob>> result;
    std::set<std::string> ids;
    for (std::string line; std::getline(std::cin, line);) {
        if (line.size() > 24000 || result.size() >= 1000)
            throw std::runtime_error("Batch request limit exceeded");
        std::vector<std::string> fields;
        size_t start = 0;
        while (true) {
            auto end = line.find('\t', start);
            fields.push_back(line.substr(start, end == std::string::npos ? end : end - start));
            if (end == std::string::npos)
                break;
            start = end + 1;
        }
        if (fields.size() != 9 || !valid_job_id(fields[0]) || !ids.insert(fields[0]).second)
            throw std::runtime_error("Invalid or duplicate batch job ID");
        auto item = std::make_unique<BatchJob>();
        item->cfg = common;
        auto& cfg = item->cfg;
        cfg.resume_id = fields[0];
        cfg.inputs = {{true, fields[1]}};
        cfg.provider = fields[2];
        cfg.version = fields[3];
        cfg.format = fields[4];
        cfg.rights = fields[5];
        cfg.level = fields[6];
        cfg.max_bytes = positive(fields[7]);
        cfg.expected = fields[8];
        if (fields[1].size() > 8192)
            throw std::runtime_error("Batch URL too long");
        for (size_t i = 1; i <= 6; ++i) {
            if (fields[i].empty() || (i > 1 && fields[i].size() > 2048))
                throw std::runtime_error("Invalid batch metadata");
            quote(fields[i]);
        }
        if (!cfg.expected.empty() && (!terramind::is_valid_sha256_hex(cfg.expected) ||
                                      terramind::to_lower_hex(cfg.expected) != cfg.expected))
            throw std::runtime_error("Invalid batch checksum");
        item->host = check_url(fields[1]);
        result.push_back(std::move(item));
    }
    if (std::cin.bad())
        throw std::runtime_error("Batch input read failed");
    return result;
}

static std::string safe_message(std::string value) {
    if (value.size() > 4096)
        value.resize(4096);
    for (char& c : value)
        if (static_cast<unsigned char>(c) < 0x20 || static_cast<unsigned char>(c) > 0x7e)
            c = ' ';
    return value;
}

static int acquire_batch(const Options& cfg) {
    auto jobs = read_batch(cfg);
    Vault vault(cfg);
    struct MultiDeleter {
        void operator()(CURLM* m) const {
            curl_multi_cleanup(m);
        }
    };
    std::unique_ptr<CURLM, MultiDeleter> multi(curl_multi_init());
    if (!multi)
        throw std::runtime_error("curl multi init");
    multi_check(curl_multi_setopt(multi.get(), CURLMOPT_MAX_TOTAL_CONNECTIONS, long(cfg.parallel)));
    multi_check(curl_multi_setopt(multi.get(), CURLMOPT_MAX_HOST_CONNECTIONS, long(cfg.per_host)));
    std::deque<BatchJob*> pending;
    for (auto& job : jobs)
        pending.push_back(job.get());
    std::map<CURL*, BatchJob*> active;
    std::map<std::string, int> host_active;
    std::map<std::string, std::string> blocked;
    bool failed = false;
    auto fail = [&](BatchJob& job, const std::string& reason) {
        failed = true;
        std::cout << job.cfg.resume_id << "\tfailed\t" << safe_message(reason) << std::endl;
    };
    try {
        while (!pending.empty() || !active.empty()) {
            // Work-conserving round-robin: one busy host cannot starve other hosts.
            size_t candidates = pending.size();
            while (candidates-- && !pending.empty() && active.size() < size_t(cfg.parallel)) {
                auto* job = pending.front();
                pending.pop_front();
                if (blocked.contains(job->host)) {
                    fail(*job, blocked[job->host]);
                    continue;
                }
                if (host_active[job->host] >= cfg.per_host) {
                    pending.push_back(job);
                    continue;
                }
                try {
                    job->cp = load_resume(vault, job->cfg, job->cfg.inputs.front().second);
                    job->transfer = std::make_unique<Transfer>(
                        job->cfg, vault, job->cfg.inputs.front().second, "https", &job->cp);
                    set_up(*job->transfer);
                    auto* easy = job->transfer->easy;
                    multi_check(curl_multi_add_handle(multi.get(), easy));
                    active.emplace(easy, job);
                    host_active[job->host]++;
                } catch (const std::exception& error) {
                    job->transfer.reset();
                    fail(*job, error.what());
                }
            }
            int running = 0;
            multi_check(curl_multi_perform(multi.get(), &running));
            int left = 0;
            while (auto* msg = curl_multi_info_read(multi.get(), &left)) {
                if (msg->msg != CURLMSG_DONE)
                    continue;
                auto it = active.find(msg->easy_handle);
                if (it == active.end())
                    throw std::runtime_error("Unknown transfer");
                auto* job = it->second;
                auto& t = *job->transfer;
                long status = 0;
                curl_easy_getinfo(t.easy, CURLINFO_RESPONSE_CODE, &status);
                auto result = msg->data.result;
                multi_check(curl_multi_remove_handle(multi.get(), t.easy));
                active.erase(it);
                host_active[job->host]--;
                if (status == 429 || status == 503) {
                    blocked[job->host] = "Source throttled (HTTP " + std::to_string(status) +
                                         "); respect Retry-After " + t.retry_after +
                                         " before retrying";
                }
                bool fallback =
                    t.retry_full || (t.resumed_from && (status == 200 || status == 416));
                bool discard = t.invalid_resume || fallback;
                std::string error = t.error.empty() ? "HTTP " + std::to_string(status) + " / " +
                                                          curl_easy_strerror(result)
                                                    : t.error;
                std::string address;
                try {
                    if (result == CURLE_OK && t.validated && (status == 200 || status == 206) &&
                        t.error.empty()) {
                        address = t.finish();
                        vault.remove_counted(vault.resume_path(job->cfg.resume_id, ".meta"));
                    } else if (!discard && t.validated && t.error.empty()) {
                        t.save_checkpoint(true);
                    }
                } catch (const std::exception& e) {
                    error = e.what();
                    discard = true;
                    fallback = false;
                }
                if (discard)
                    t.raw.preserve(true);
                job->transfer.reset();
                if (discard) {
                    try {
                        discard_resume(vault, job->cfg.resume_id);
                    } catch (const std::exception& e) {
                        fail(*job, e.what());
                        continue;
                    }
                }
                if (!address.empty()) {
                    std::cout << job->cfg.resume_id << "\tcompleted\t" << address << std::endl;
                } else if (fallback && job->restarts++ == 0) {
                    pending.push_front(job);
                } else {
                    if (blocked.contains(job->host))
                        error = blocked[job->host];
                    fail(*job, error);
                }
            }
            if (!active.empty())
                multi_check(curl_multi_poll(multi.get(), nullptr, 0, 1000, nullptr));
        }
    } catch (...) {
        for (auto& [easy, job] : active) {
            curl_multi_remove_handle(multi.get(), easy);
            job->transfer.reset();
        }
        throw;
    }
    return failed ? 1 : 0;
}

static int acquire(const Options& cfg) {
    Vault vault(cfg);
    if (!cfg.resume_id.empty())
        return acquire_resumable(cfg, vault);
    bool failed = false;
    std::vector<std::string> urls;
    for (auto& [remote, input] : cfg.inputs) {
        if (remote) {
            urls.push_back(input);
            continue;
        }
        try {
            if (!fs::is_regular_file(input))
                throw std::runtime_error("Local input must be a regular file");
            // The origin is declared as local, never a provider-verified measurement.
            Transfer t(cfg, vault, fs::path(input).filename().string(), "local_file");
            std::ifstream in(input, std::ios::binary);
            if (!in)
                throw std::runtime_error("Cannot read local file");
            std::array<char, 65536> buf{};
            while (in.read(buf.data(), buf.size()) || in.gcount())
                t.raw.append(buf.data(), static_cast<size_t>(in.gcount()), cfg.max_bytes);
            if (!in.eof() || in.bad())
                throw std::runtime_error("Local input read failed");
            std::cout << t.finish() << std::endl;
        } catch (const std::exception& e) {
            std::cerr << "Local acquisition failed: " << e.what() << '\n';
            failed = true;
        }
    }
    if (urls.empty())
        return failed ? 1 : 0;
    // The multi handle is destroyed after its owned easy handles are detached.
    struct MultiDeleter {
        void operator()(CURLM* m) const {
            curl_multi_cleanup(m);
        }
    };
    std::unique_ptr<CURLM, MultiDeleter> multi(curl_multi_init());
    if (!multi)
        throw std::runtime_error("curl multi init");
    multi_check(curl_multi_setopt(multi.get(), CURLMOPT_MAX_TOTAL_CONNECTIONS, long(cfg.parallel)));
    multi_check(curl_multi_setopt(multi.get(), CURLMOPT_MAX_HOST_CONNECTIONS, 2L));
    std::map<CURL*, std::unique_ptr<Transfer>> active;
    size_t next = 0;
    try {
        while (next < urls.size() || !active.empty()) {
            while (next < urls.size() && active.size() < size_t(cfg.parallel)) {
                auto t = std::make_unique<Transfer>(cfg, vault, urls[next++], "https");
                set_up(*t);
                auto easy = t->easy;
                active.emplace(easy, std::move(t));
                multi_check(curl_multi_add_handle(multi.get(), easy));
            }
            int running = 0;
            multi_check(curl_multi_perform(multi.get(), &running));
            int left = 0;
            while (auto* msg = curl_multi_info_read(multi.get(), &left)) {
                if (msg->msg != CURLMSG_DONE)
                    continue;
                auto it = active.find(msg->easy_handle);
                auto& t = *it->second;
                long status = 0;
                curl_easy_getinfo(t.easy, CURLINFO_RESPONSE_CODE, &status);
                auto result = msg->data.result;
                multi_check(curl_multi_remove_handle(multi.get(), t.easy));
                try {
                    if (result != CURLE_OK || status != 200 || !t.error.empty())
                        throw std::runtime_error(t.error.empty()
                                                     ? "HTTP " + std::to_string(status) + " / " +
                                                           curl_easy_strerror(result)
                                                     : t.error);
                    std::cout << t.finish() << std::endl;
                } catch (const std::exception& e) {
                    std::cerr << "Remote acquisition failed: " << e.what() << '\n';
                    failed = true;
                }
                active.erase(it);
            }
            if (!active.empty())
                multi_check(curl_multi_poll(multi.get(), nullptr, 0, 1000, nullptr));
        }
    } catch (...) {
        for (auto& [easy, t] : active)
            curl_multi_remove_handle(multi.get(), easy);
        throw;
    }
    return failed ? 1 : 0;
}

int main(int argc, char** argv) {
    try {
        Options cfg;
        for (int i = 1; i < argc; ++i) {
            std::string arg = argv[i];
            if (arg == "--help") {
                std::cout << "terramind_harvester --provider NAME --version VERSION --format "
                             "FORMAT --rights RIGHTS --level LEVEL\n"
                          << "  --url HTTPS_URL and/or --file FILE (repeatable) [--vault PATH] "
                             "[--quota-bytes N]\n"
                          << "  [--max-bytes N] [--concurrency 1..16] [--expected-sha256 HASH "
                             "(single input)] [--ca-file PATH] [--resume-id 32_HEX (single URL)]\n";
                return 0;
            }
            if (arg == "--batch-stdin") {
                cfg.batch_stdin = true;
                continue;
            }
            if (++i >= argc)
                throw std::runtime_error("Missing argument value");
            std::string value = argv[i];
            if (arg == "--vault")
                cfg.root = value;
            else if (arg == "--quota-bytes")
                cfg.quota = positive(value);
            else if (arg == "--max-bytes")
                cfg.max_bytes = positive(value);
            else if (arg == "--concurrency") {
                auto n = positive(value);
                if (n > 16)
                    throw std::runtime_error("Concurrency must be 1..16");
                cfg.parallel = int(n);
            } else if (arg == "--per-host") {
                auto n = positive(value);
                if (n > 4)
                    throw std::runtime_error("Per-host concurrency must be 1..4");
                cfg.per_host = int(n);
            } else if (arg == "--provider")
                cfg.provider = value;
            else if (arg == "--version")
                cfg.version = value;
            else if (arg == "--format")
                cfg.format = value;
            else if (arg == "--rights")
                cfg.rights = value;
            else if (arg == "--level")
                cfg.level = value;
            else if (arg == "--expected-sha256")
                cfg.expected = terramind::to_lower_hex(value);
            else if (arg == "--ca-file")
                cfg.ca = value;
            else if (arg == "--resume-id")
                cfg.resume_id = value;
            else if (arg == "--file" || arg == "--url")
                cfg.inputs.emplace_back(arg == "--url", value);
            else
                throw std::runtime_error("Unknown argument: " + arg);
        }
        if (cfg.batch_stdin) {
            if (!cfg.inputs.empty() || !cfg.resume_id.empty())
                throw std::runtime_error("Batch and direct modes are exclusive");
            CurlGlobal init;
            return acquire_batch(cfg);
        }
        if (cfg.inputs.empty() || cfg.provider.empty() || cfg.version.empty() ||
            cfg.format.empty() || cfg.rights.empty() || cfg.level.empty())
            throw std::runtime_error("Explicit source metadata and at least one input required");
        for (const auto& val : {cfg.provider, cfg.version, cfg.format, cfg.rights, cfg.level}) {
            if (val.size() > 2048)
                throw std::runtime_error("Metadata field too long");
            quote(val);
        }
        if (!cfg.expected.empty() &&
            (cfg.inputs.size() != 1 || !terramind::is_valid_sha256_hex(cfg.expected)))
            throw std::runtime_error("Expected SHA-256 requires one input and valid full digest");
        if (!cfg.resume_id.empty() &&
            (cfg.inputs.size() != 1 || !cfg.inputs.front().first || cfg.resume_id.size() != 32 ||
             !std::all_of(cfg.resume_id.begin(), cfg.resume_id.end(),
                          [](char c) { return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'); })))
            throw std::runtime_error(
                "Resume ID must be 32 lowercase hex characters for one HTTPS URL");
        CurlGlobal init;
        for (const auto& [remote, input] : cfg.inputs) {
            if (remote) {
                if (input.size() > 8192)
                    throw std::runtime_error("URL too long");
                quote(input);
                check_url(input);
            }
        }
        return acquire(cfg);
    } catch (const std::exception& e) {
        std::cerr << "Harvester: " << e.what() << '\n';
        return 1;
    }
}
