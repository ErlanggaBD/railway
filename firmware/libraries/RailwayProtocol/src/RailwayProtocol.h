/* Protokol teks Railway Crossing AI System.
 *
 * Frame: TYPE|k=v;...*CS
 * CS: CRC16-CCITT-FALSE, poly 0x1021, init 0xFFFF, tanpa refleksi, xorout 0.
 * Spesifikasi ini mengikuti app/protocol.py di sisi PC.
 */
#ifndef RAILWAY_PROTOCOL_H
#define RAILWAY_PROTOCOL_H

#include <ctype.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

namespace RailwayProtocol {

static const size_t MAX_FRAME = 256;

inline uint16_t crc16(const char *data, size_t len)
{
    uint16_t crc = 0xFFFF;
    for (size_t i = 0; i < len; ++i) {
        crc ^= (uint16_t)((uint8_t)data[i] << 8);
        for (int bit = 0; bit < 8; ++bit) {
            if (crc & 0x8000) {
                crc = (uint16_t)((crc << 1) ^ 0x1021);
            } else {
                crc = (uint16_t)(crc << 1);
            }
        }
    }
    return crc;
}

inline bool validTypeN(const char *type, size_t len)
{
    static const char *daftar[] = {
        "STATE", "HEART", "MODULE", "ACK", "CMD", "PING", "PONG"
    };
    for (size_t i = 0; i < sizeof(daftar) / sizeof(daftar[0]); ++i) {
        if (strlen(daftar[i]) == len && memcmp(daftar[i], type, len) == 0) {
            return true;
        }
    }
    return false;
}

/* Tambah field ke buffer isi frame. Isi awal harus string kosong. */
inline bool appendField(char *buffer, size_t cap, const char *key, const char *value)
{
    if (!buffer || !key || !value || cap == 0) {
        return false;
    }
    size_t used = strlen(buffer);
    if (used + 1 >= cap) {
        return false;
    }
    int n = snprintf(buffer + used, cap - used, "%s%s=%s",
                     used ? ";" : "", key, value);
    return n >= 0 && (size_t)n < cap - used;
}

/* Bangun frame lengkap tanpa terminator baris. Return 0 bila gagal. */
inline size_t formatFrame(char *out, size_t cap, const char *type, const char *fields)
{
    if (!out || !type || cap < 16 || !validTypeN(type, strlen(type))) {
        return 0;
    }
    int n = snprintf(out, cap, "%s|%s", type, fields ? fields : "");
    if (n < 0 || (size_t)n >= cap) {
        return 0;
    }
    uint16_t crc = crc16(out, (size_t)n);
    int m = snprintf(out + n, cap - (size_t)n, "*%04X", crc);
    if (m < 0 || (size_t)m >= cap - (size_t)n) {
        return 0;
    }
    size_t total = (size_t)n + (size_t)m;
    return total <= MAX_FRAME ? total : 0;
}

inline int hexDigit(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    return -1;
}

/* Parse dan validasi CRC. Type dan fields disalin ke buffer caller. */
inline bool parseFrame(const char *frame, char *type, size_t typeCap,
                       char *fields, size_t fieldCap)
{
    if (!frame || !type || !fields || typeCap == 0 || fieldCap == 0) {
        return false;
    }
    while (*frame == ' ' || *frame == '\r' || *frame == '\n' || *frame == '\t') {
        ++frame;
    }
    size_t len = strlen(frame);
    while (len > 0 && isspace((unsigned char)frame[len - 1])) {
        --len;
    }
    if (len == 0 || len > MAX_FRAME) {
        return false;
    }

    const char *end = frame + len;
    const char *star = NULL;
    for (const char *p = frame; p < end; ++p) {
        if (*p == '*') {
            star = p;
        }
    }
    if (!star || (size_t)(end - star) != 5) {
        return false;
    }

    uint16_t got = 0;
    for (int i = 1; i < 5; ++i) {
        int digit = hexDigit(star[i]);
        if (digit < 0) {
            return false;
        }
        got = (uint16_t)((got << 4) | (uint16_t)digit);
    }
    size_t bodyLen = (size_t)(star - frame);
    if (got != crc16(frame, bodyLen)) {
        return false;
    }

    const char *pipe = (const char *)memchr(frame, '|', bodyLen);
    if (!pipe) {
        return false;
    }
    size_t typeLen = (size_t)(pipe - frame);
    if (typeLen == 0 || typeLen >= typeCap || !validTypeN(frame, typeLen)) {
        return false;
    }
    memcpy(type, frame, typeLen);
    type[typeLen] = '\0';

    size_t fieldLen = bodyLen - typeLen - 1;
    if (fieldLen >= fieldCap) {
        return false;
    }
    memcpy(fields, pipe + 1, fieldLen);
    fields[fieldLen] = '\0';
    return true;
}

/* Ambil nilai k=v dari bagian field. Return false bila kunci tidak ada. */
inline bool fieldValue(const char *fields, const char *key, char *out, size_t cap)
{
    if (!fields || !key || !out || cap == 0) {
        return false;
    }
    size_t keyLen = strlen(key);
    const char *p = fields;
    while (*p) {
        const char *semi = strchr(p, ';');
        size_t itemLen = semi ? (size_t)(semi - p) : strlen(p);
        const char *eq = (const char *)memchr(p, '=', itemLen);
        if (eq) {
            size_t foundLen = (size_t)(eq - p);
            if (foundLen == keyLen && memcmp(p, key, keyLen) == 0) {
                size_t valueLen = itemLen - foundLen - 1;
                if (valueLen >= cap) {
                    return false;
                }
                memcpy(out, eq + 1, valueLen);
                out[valueLen] = '\0';
                return true;
            }
        }
        if (!semi) {
            break;
        }
        p = semi + 1;
    }
    return false;
}

}  // namespace RailwayProtocol

#endif  // RAILWAY_PROTOCOL_H
