// Шифрование Wi-Fi пароля в NVS (SHA-256-CTR + тег, ключ из MAC платы).
#pragma once

#include <Arduino.h>

#include <cstddef>

namespace ledhub {
namespace wifi_pass {

// Шифрует пароль (1..64 байт) в hex-blob; пустая строка при ошибке.
String encrypt(const char* plain);

// Расшифровывает hex-blob в out (cap включает терминатор); false при ошибке.
bool decrypt(const String& encoded, char* out, size_t cap);

}  // namespace wifi_pass
}  // namespace ledhub
