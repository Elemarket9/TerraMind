// SPDX-License-Identifier: Apache-2.0
// Native streaming acquisition. Never interpret bytes as observations here.
#include "core/sha256.hpp"

#include <algorithm>
#include <array>
#include <cerrno>
#include <charconv>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <map>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>
#include <curl/curl.h>
#include <openssl/rand.h>
#include <fcntl.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

namespace fs = std::filesystem;
using terramind::Sha256Hasher;
using U64 = std::uint64_t;

static std::runtime_error sys_error(const std::string& what) {
    return std::runtime_error(what + ": " + std::strerror(errno));
}

class Fd {
    int fd_ = -1;
public:
    explicit Fd(int fd) : fd_(fd) { if (fd < 0) throw sys_error("open"); }
    ~Fd() { if (fd_ >= 0) ::close(fd_); }
    Fd(const Fd&) = delete;
    Fd& operator=(const Fd&) = delete;
    int get() const { return fd_; }
    void sync() const { if (::fsync(fd_) != 0) throw sys_error("fsync"); }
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
    if (!path.parent_path().empty()) sync_dir(path.parent_path());
}

static std::string random_id() {
    std::array<unsigned char, 16> bytes{};
    if (RAND_bytes(bytes.data(), bytes.size()) != 1) throw std::runtime_error("Random ID failed");
    std::ostringstream out;
    for (auto b : bytes) out << std::hex << std::setw(2) << std::setfill('0') << int(b);
    return out.str();
}

static std::string utc_now() {
    const auto now = std::chrono::system_clock::to_time_t(std::chrono::system_clock::now());
    std::tm t{};
    if (!gmtime_r(&now, &t)) throw std::runtime_error("UTC conversion failed");
    char buf[32];
    if (!std::strftime(buf, sizeof(buf), "%Y-%m-%dT%H:%M:%SZ", &t))
        throw std::runtime_error("UTC formatting failed");
    return buf;
}

// Metadata is ASCII-only in this first CLI, so JSON encoding is unambiguous.
static std::string quote(const std::string& value) {
    std::string out = "\"";
    for (unsigned char c : value) {
        if (c < 0x20 || c > 0x7e) throw std::runtime_error("Metadata must be printable ASCII");
        if (c == '"' || c == '\\') out += '\\';
        out += char(c);
    }
    return out + "\"";
}

static U64 positive(const std::string& s) {
    U64 v = 0;
    auto [p, ec] = std::from_chars(s.data(), s.data()+s.size(), v);
    if (ec != std::errc{} || p != s.data()+s.size() || !v ||
        v > U64(std::numeric_limits<std::int64_t>::max()))
        throw std::runtime_error("Expected bounded positive integer");
    return v;
}

struct Options {
    fs::path root = ".terramind-vault";
    U64 quota = 10ull * 1024 * 1024 * 1024, max_bytes = 128ull * 1024 * 1024;
    int parallel = 4;
    std::string provider, version, format, rights, level, expected, ca;
    std::vector<std::pair<bool, std::string>> inputs;
};

struct CurlGlobal {
    CurlGlobal() { if (curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) throw std::runtime_error("curl init"); }
    ~CurlGlobal() { curl_global_cleanup(); }
};
struct UrlDeleter { void operator()(CURLU* p) const { curl_url_cleanup(p); } };
static void check_url(const std::string& value) {
    std::unique_ptr<CURLU, UrlDeleter> url(curl_url());
    if (!url || curl_url_set(url.get(), CURLUPART_URL, value.c_str(), 0) != CURLUE_OK)
        throw std::runtime_error("Malformed URL");
    char* scheme = nullptr;
    if (curl_url_get(url.get(), CURLUPART_SCHEME, &scheme, 0) != CURLUE_OK)
        throw std::runtime_error("URL scheme required");
    std::string protocol(scheme); curl_free(scheme);
    if (protocol != "https") throw std::runtime_error("HTTPS required");
    for (auto part : {CURLUPART_USER, CURLUPART_PASSWORD, CURLUPART_FRAGMENT}) {
        char* result = nullptr;
        if (curl_url_get(url.get(), part, &result, 0) == CURLUE_OK) {
            curl_free(result);
            throw std::runtime_error("Credentials and fragments not allowed in acquisition URLs");
        }
    }
}

class Vault {
    fs::path root_, stage_;
    std::unique_ptr<Fd> lock_;
    U64 quota_, used_ = 0;
    void account(U64 n) {
        if (n > quota_ - used_) throw std::runtime_error("Vault byte quota exceeded");
        used_ += n;
    }
public:
    explicit Vault(const Options& cfg) : root_(fs::absolute(cfg.root)), stage_(root_/"harvester-staging"), quota_(cfg.quota) {
        make_dir(root_);
        lock_ = std::make_unique<Fd>(::open((root_/".writer.lock").c_str(),
                            O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0600));
        if (flock(lock_->get(), LOCK_EX | LOCK_NB) != 0) throw std::runtime_error("Vault already has a writer");
        make_dir(stage_);
        // An interrupted transfer is discarded, not appended to an unverified source version.
        for (const auto& entry : fs::directory_iterator(stage_)) {
            if (!entry.is_regular_file() || entry.is_symlink() ||
                !entry.path().filename().string().starts_with("part-"))
                throw std::runtime_error("Unexpected entry in staging directory");
            fs::remove(entry.path());
        }
        sync_dir(stage_);
        for (const auto& entry : fs::recursive_directory_iterator(root_)) {
            if (entry.is_symlink()) throw std::runtime_error("Symlinks not supported inside Vault");
            if (entry.is_regular_file()) account(entry.file_size());
        }
    }

    fs::path temporary() const { return stage_/("part-"+random_id()); }
    void reserve(U64 n) { account(n); }
    void release(U64 n) { used_ -= n; }

    std::string publish(const fs::path& temp, const std::string& kind, const std::string& digest, U64 size) {
        auto base = root_/kind;
        make_dir(base);
        auto folder = base/digest.substr(0,2);
        make_dir(folder);
        auto path = folder/digest.substr(2);
        bool duplicate = false;
        if (::link(temp.c_str(), path.c_str()) != 0) {
            if (errno != EEXIST) throw sys_error("Atomic publication");
            if (fs::is_symlink(path) || !fs::is_regular_file(path) ||
                fs::file_size(path) != size || Sha256Hasher::hash_file(path) != digest)
                throw std::runtime_error("Existing Vault object failed integrity verification");
            duplicate = true;
        }
        sync_dir(folder);
        // A crash between link and staging cleanup leaves only a complete object.
        fs::remove(temp);
        if (duplicate) release(size);
        sync_dir(stage_);
        return digest;
    }
};

class Stage {
    Vault& vault_;
    fs::path path_;
    Fd fd_;
    U64 bytes_ = 0;
    bool published_ = false;
public:
    explicit Stage(Vault& vault) : vault_(vault), path_(vault.temporary()),
        fd_(::open(path_.c_str(), O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600)) {}
    ~Stage() {
        if (!published_) {
            std::error_code ec;
            if (fs::remove(path_, ec)) vault_.release(bytes_);
        }
    }
    U64 size() const { return bytes_; }
    void append(const char* data, size_t n, U64 max) {
        if (n > max - bytes_) throw std::runtime_error("Acquisition byte limit exceeded");
        vault_.reserve(n);
        // Reserve the whole chunk before writing. If the write fails, discard the stage.
        bytes_ += n;
        while (n) {
            const auto result = ::write(fd_.get(), data, n);
            if (result < 0 && errno == EINTR) continue;
            if (result <= 0) throw sys_error("Write");
            data += result; n -= static_cast<size_t>(result);
        }
    }
    std::string seal(const std::string& expect = "") {
        if (fchmod(fd_.get(), 0444) != 0) throw sys_error("chmod");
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

struct Transfer {
    const Options& cfg;
    Vault& vault;
    std::string source, origin, started, id, error, etag, last_modified, content_type;
    Stage raw;
    CURL* easy = nullptr;
    Transfer(const Options& cfg_, Vault& vault_, std::string source_, std::string origin_)
        : cfg(cfg_), vault(vault_), source(std::move(source_)), origin(std::move(origin_)),
          started(utc_now()), id(random_id()), raw(vault) {}
    ~Transfer() { if (easy) curl_easy_cleanup(easy); }

    std::string finish() {
        if (!raw.size()) throw std::runtime_error("Empty acquisition rejected");
        auto digest = raw.seal(cfg.expected);
        // A separate content-addressed manifest for every acquisition, including deduplicated bytes.
        std::map<std::string, std::string> fields{
            {"acquired_at", quote(utc_now())}, {"acquisition_id", quote(id)},
            {"byte_size", std::to_string(raw.size())}, {"content_type", quote(content_type)},
            {"dataset_version", quote(cfg.version)}, {"etag", quote(etag)},
            {"expected_sha256", cfg.expected.empty() ? "null" : quote(cfg.expected)},
            {"format", quote(cfg.format)}, {"last_modified", quote(last_modified)},
            {"metadata_origin", quote("operator_supplied")},
            {"origin", quote(origin)}, {"processing_level", quote(cfg.level)},
            {"provider", quote(cfg.provider)}, {"rights", quote(cfg.rights)},
            {"schema", quote("terramind.acquisition.v1")}, {"sha256", quote(digest)},
            {"source_uri", quote(source)}, {"started_at", quote(started)}};
        std::string json = "{";
        for (auto& [key, value] : fields) {
            if (json.size() > 1) json += ',';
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
    if (size && n > std::numeric_limits<size_t>::max()/size) return 0;
    size_t bytes = size*n;
    try {
        long status = 0;
        curl_easy_getinfo(t.easy, CURLINFO_RESPONSE_CODE, &status);
        if (status != 200) { t.error = "Only complete HTTP 200 responses accepted"; return 0; }
        t.raw.append(ptr, bytes, t.cfg.max_bytes);
        return bytes;
    } catch (const std::exception& e) { t.error = e.what(); return 0; }
    catch (...) { return 0; }
}

static size_t header(char* ptr, size_t size, size_t n, void* data) noexcept {
    auto& t = *static_cast<Transfer*>(data);
    if (size && n > std::numeric_limits<size_t>::max()/size) return 0;
    const auto bytes = size*n;
    try {
        std::string s(ptr, bytes);
        if (s.starts_with("HTTP/")) {
            t.etag.clear(); t.last_modified.clear(); t.content_type.clear();
        }
        auto colon = s.find(':');
        if (colon != std::string::npos) {
            auto key = s.substr(0,colon);
            for (char& c : key) if (c >= 'A' && c <= 'Z') c += 'a'-'A';
            auto value = s.substr(colon+1);
            auto first = value.find_first_not_of(" \t\r\n");
            auto last = value.find_last_not_of(" \t\r\n");
            value = first == std::string::npos ? "" : value.substr(first,last-first+1);
            if (value.size() > 2048) { t.error = "Oversized metadata header"; return 0; }
            if (key == "etag") t.etag = value;
            else if (key == "last-modified") t.last_modified = value;
            else if (key == "content-type") t.content_type = value;
            else if (key == "content-encoding" && !value.empty() && value != "identity") {
                t.error = "Non-identity content encoding rejected"; return 0;
            } else if (key == "content-range") {
                t.error = "Partial response rejected"; return 0;
            }
        }
        return bytes;
    } catch (...) { return 0; }
}

static void curl_check(CURLcode r) { if (r != CURLE_OK) throw std::runtime_error(curl_easy_strerror(r)); }
static void multi_check(CURLMcode r) { if (r != CURLM_OK) throw std::runtime_error(curl_multi_strerror(r)); }
static void set_up(Transfer& t) {
    check_url(t.source);
    t.easy = curl_easy_init();
    if (!t.easy) throw std::runtime_error("curl easy init");
#define SET(opt, val) curl_check(curl_easy_setopt(t.easy, opt, val))
    SET(CURLOPT_URL, t.source.c_str());
    SET(CURLOPT_PROTOCOLS_STR, "https");
    SET(CURLOPT_FOLLOWLOCATION, 0L);
    SET(CURLOPT_SSL_VERIFYPEER, 1L); SET(CURLOPT_SSL_VERIFYHOST, 2L);
    if (!t.cfg.ca.empty()) SET(CURLOPT_CAINFO, t.cfg.ca.c_str());
    SET(CURLOPT_CONNECTTIMEOUT, 15L); SET(CURLOPT_TIMEOUT, 300L);
    SET(CURLOPT_LOW_SPEED_LIMIT, 1L); SET(CURLOPT_LOW_SPEED_TIME, 60L);
    SET(CURLOPT_NOSIGNAL, 1L);
    SET(CURLOPT_MAXFILESIZE_LARGE, static_cast<curl_off_t>(t.cfg.max_bytes));
    SET(CURLOPT_ACCEPT_ENCODING, "identity"); SET(CURLOPT_HTTP_CONTENT_DECODING, 0L);
    SET(CURLOPT_USERAGENT, "TerraMind-Harvester/0.3");
    SET(CURLOPT_WRITEFUNCTION, body); SET(CURLOPT_WRITEDATA, &t);
    SET(CURLOPT_HEADERFUNCTION, header); SET(CURLOPT_HEADERDATA, &t);
#undef SET
}

static int acquire(const Options& cfg) {
    Vault vault(cfg);
    bool failed = false;
    std::vector<std::string> urls;
    for (auto& [remote, input] : cfg.inputs) {
        if (remote) { urls.push_back(input); continue; }
        try {
            if (!fs::is_regular_file(input)) throw std::runtime_error("Local input must be a regular file");
            // The origin is declared as local, never a provider-verified measurement.
            Transfer t(cfg, vault, fs::path(input).filename().string(), "local_file");
            std::ifstream in(input, std::ios::binary);
            if (!in) throw std::runtime_error("Cannot read local file");
            std::array<char,65536> buf{};
            while (in.read(buf.data(), buf.size()) || in.gcount())
                t.raw.append(buf.data(), static_cast<size_t>(in.gcount()), cfg.max_bytes);
            if (!in.eof() || in.bad()) throw std::runtime_error("Local input read failed");
            std::cout << t.finish() << std::endl;
        } catch (const std::exception& e) { std::cerr << "Local acquisition failed: " << e.what() << '\n'; failed = true; }
    }
    if (urls.empty()) return failed ? 1 : 0;
    // The multi handle is destroyed after its owned easy handles are detached.
    struct MultiDeleter { void operator()(CURLM* m) const { curl_multi_cleanup(m); } };
    std::unique_ptr<CURLM,MultiDeleter> multi(curl_multi_init());
    if (!multi) throw std::runtime_error("curl multi init");
    multi_check(curl_multi_setopt(multi.get(), CURLMOPT_MAX_TOTAL_CONNECTIONS, long(cfg.parallel)));
    multi_check(curl_multi_setopt(multi.get(), CURLMOPT_MAX_HOST_CONNECTIONS, 2L));
    std::map<CURL*,std::unique_ptr<Transfer>> active;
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
                if (msg->msg != CURLMSG_DONE) continue;
                auto it = active.find(msg->easy_handle);
                auto& t = *it->second;
                long status = 0;
                curl_easy_getinfo(t.easy, CURLINFO_RESPONSE_CODE, &status);
                auto result = msg->data.result;
                multi_check(curl_multi_remove_handle(multi.get(), t.easy));
                try {
                    if (result != CURLE_OK || status != 200 || !t.error.empty())
                        throw std::runtime_error(t.error.empty() ? "HTTP "+std::to_string(status)+" / "+curl_easy_strerror(result) : t.error);
                    std::cout << t.finish() << std::endl;
                } catch (const std::exception& e) { std::cerr << "Remote acquisition failed: " << e.what() << '\n'; failed = true; }
                active.erase(it);
            }
            if (!active.empty()) multi_check(curl_multi_poll(multi.get(), nullptr,0,1000,nullptr));
        }
    } catch (...) {
        for (auto& [easy,t] : active) curl_multi_remove_handle(multi.get(), easy);
        throw;
    }
    return failed ? 1 : 0;
}

int main(int argc, char** argv) {
    try {
        Options cfg;
        for (int i=1;i<argc;++i) {
            std::string arg = argv[i];
            if (arg == "--help") {
                std::cout << "terramind_harvester --provider NAME --version VERSION --format FORMAT --rights RIGHTS --level LEVEL\n"
                          << "  --url HTTPS_URL and/or --file FILE (repeatable) [--vault PATH] [--quota-bytes N]\n"
                          << "  [--max-bytes N] [--concurrency 1..16] [--expected-sha256 HASH (single input)] [--ca-file PATH]\n";
                return 0;
            }
            if (++i >= argc) throw std::runtime_error("Missing argument value");
            std::string value = argv[i];
            if (arg == "--vault") cfg.root = value;
            else if (arg == "--quota-bytes") cfg.quota = positive(value);
            else if (arg == "--max-bytes") cfg.max_bytes = positive(value);
            else if (arg == "--concurrency") { auto n = positive(value); if (n>16) throw std::runtime_error("Concurrency must be 1..16"); cfg.parallel=int(n); }
            else if (arg == "--provider") cfg.provider = value;
            else if (arg == "--version") cfg.version = value;
            else if (arg == "--format") cfg.format = value;
            else if (arg == "--rights") cfg.rights = value;
            else if (arg == "--level") cfg.level = value;
            else if (arg == "--expected-sha256") cfg.expected = terramind::to_lower_hex(value);
            else if (arg == "--ca-file") cfg.ca = value;
            else if (arg == "--file" || arg == "--url") cfg.inputs.emplace_back(arg=="--url",value);
            else throw std::runtime_error("Unknown argument: "+arg);
        }
        if (cfg.inputs.empty() || cfg.provider.empty() || cfg.version.empty() ||
            cfg.format.empty() || cfg.rights.empty() || cfg.level.empty())
            throw std::runtime_error("Explicit source metadata and at least one input required");
        for (const auto& val : {cfg.provider,cfg.version,cfg.format,cfg.rights,cfg.level}) {
            if (val.size()>2048) throw std::runtime_error("Metadata field too long");
            quote(val);
        }
        if (!cfg.expected.empty() && (cfg.inputs.size()!=1 || !terramind::is_valid_sha256_hex(cfg.expected)))
            throw std::runtime_error("Expected SHA-256 requires one input and valid full digest");
        CurlGlobal init;
        for (const auto& [remote, input] : cfg.inputs) {
            if (remote) { if (input.size()>8192) throw std::runtime_error("URL too long"); quote(input); check_url(input); }
        }
        return acquire(cfg);
    } catch (const std::exception& e) { std::cerr << "Harvester: " << e.what() << '\n'; return 1; }
}
