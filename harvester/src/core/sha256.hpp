// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <memory>
#include <string>

namespace terramind {

class Sha256Hasher {
  public:
    Sha256Hasher();
    ~Sha256Hasher();

    Sha256Hasher(const Sha256Hasher&) = delete;
    Sha256Hasher& operator=(const Sha256Hasher&) = delete;

    void update(const void* data, std::size_t size);
    std::string finalize_hex();
    std::string snapshot_hex() const;
    void reset();

    static std::string hash_bytes(const void* data, std::size_t size);
    static std::string hash_file(const std::filesystem::path& path, int64_t* out_size = nullptr);

  private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

inline bool is_valid_sha256_hex(const std::string& hex) {
    if (hex.size() != 64) {
        return false;
    }
    for (char c : hex) {
        const bool ok = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
        if (!ok) {
            return false;
        }
    }
    return true;
}

inline std::string to_lower_hex(std::string s) {
    for (char& c : s) {
        if (c >= 'A' && c <= 'F') {
            c = static_cast<char>(c - 'A' + 'a');
        }
    }
    return s;
}

} // namespace terramind
