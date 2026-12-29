// SPDX-License-Identifier: Apache-2.0
#include "core/sha256.hpp"

#include <array>
#include <fstream>
#include <iomanip>
#include <sstream>
#include <stdexcept>

#include <openssl/evp.h>

namespace terramind {

struct Sha256Hasher::Impl {
    EVP_MD_CTX* ctx = nullptr;

    Impl() {
        ctx = EVP_MD_CTX_new();
        if (!ctx) {
            throw std::runtime_error("EVP_MD_CTX_new failed");
        }
        if (EVP_DigestInit_ex(ctx, EVP_sha256(), nullptr) != 1) {
            EVP_MD_CTX_free(ctx);
            throw std::runtime_error("EVP_DigestInit_ex(SHA256) failed");
        }
    }

    ~Impl() {
        if (ctx) {
            EVP_MD_CTX_free(ctx);
        }
    }
};

Sha256Hasher::Sha256Hasher() : impl_(std::make_unique<Impl>()) {}
Sha256Hasher::~Sha256Hasher() = default;

void Sha256Hasher::reset() {
    if (EVP_DigestInit_ex(impl_->ctx, EVP_sha256(), nullptr) != 1) {
        throw std::runtime_error("EVP_DigestInit_ex reset failed");
    }
}

void Sha256Hasher::update(const void* data, std::size_t size) {
    if (size == 0) {
        return;
    }
    if (EVP_DigestUpdate(impl_->ctx, data, size) != 1) {
        throw std::runtime_error("EVP_DigestUpdate failed");
    }
}

std::string Sha256Hasher::finalize_hex() {
    std::array<unsigned char, EVP_MAX_MD_SIZE> digest{};
    unsigned int digest_len = 0;
    if (EVP_DigestFinal_ex(impl_->ctx, digest.data(), &digest_len) != 1) {
        throw std::runtime_error("EVP_DigestFinal_ex failed");
    }
    std::ostringstream oss;
    oss << std::hex << std::setfill('0');
    for (unsigned int i = 0; i < digest_len; ++i) {
        oss << std::setw(2) << static_cast<int>(digest[i]);
    }
    return oss.str();
}

std::string Sha256Hasher::snapshot_hex() const {
    Sha256Hasher copy;
    if (EVP_MD_CTX_copy_ex(copy.impl_->ctx, impl_->ctx) != 1)
        throw std::runtime_error("Cannot copy SHA256 state");
    return copy.finalize_hex();
}

std::string Sha256Hasher::hash_bytes(const void* data, std::size_t size) {
    Sha256Hasher h;
    h.update(data, size);
    return h.finalize_hex();
}

std::string Sha256Hasher::hash_file(const std::filesystem::path& path, int64_t* out_size) {
    std::ifstream file(path, std::ios::binary);
    if (!file) {
        throw std::runtime_error("Cannot open file for hashing: " + path.string());
    }
    Sha256Hasher hasher;
    std::array<char, 256 * 1024> buf{};
    int64_t total = 0;
    while (file) {
        file.read(buf.data(), static_cast<std::streamsize>(buf.size()));
        const std::streamsize n = file.gcount();
        if (n > 0) {
            hasher.update(buf.data(), static_cast<std::size_t>(n));
            total += static_cast<int64_t>(n);
        }
    }
    if (file.bad()) {
        throw std::runtime_error("I/O error while hashing file: " + path.string());
    }
    if (out_size) {
        *out_size = total;
    }
    return hasher.finalize_hex();
}

} // namespace terramind
