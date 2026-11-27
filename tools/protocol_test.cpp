/* Uji host untuk library protokol firmware. Tidak butuh papan hardware. */
#include <cassert>
#include <cstdio>
#include <cstring>

#include "../firmware/libraries/RailwayProtocol/src/RailwayProtocol.h"

int main()
{
    using namespace RailwayProtocol;

    assert(crc16("123456789", 9) == 0x29B1);

    char frame[MAX_FRAME] = "";
    size_t panjang = formatFrame(frame, sizeof(frame), "STATE", "palang=1;alarm=0;seq=7");
    assert(panjang > 0);
    assert(strlen(frame) == panjang);

    char type[16] = "";
    char fields[200] = "";
    assert(parseFrame(frame, type, sizeof(type), fields, sizeof(fields)));
    assert(strcmp(type, "STATE") == 0);
    assert(strcmp(fields, "palang=1;alarm=0;seq=7") == 0);

    char value[32] = "";
    assert(fieldValue(fields, "palang", value, sizeof(value)));
    assert(strcmp(value, "1") == 0);
    assert(fieldValue(fields, "seq", value, sizeof(value)));
    assert(strcmp(value, "7") == 0);
    assert(!fieldValue(fields, "missing", value, sizeof(value)));

    char rusak[MAX_FRAME];
    snprintf(rusak, sizeof(rusak), "%s", frame);
    rusak[panjang - 1] = rusak[panjang - 1] == 'A' ? 'B' : 'A';
    assert(!parseFrame(rusak, type, sizeof(type), fields, sizeof(fields)));

    assert(!parseFrame("STATE|palang=1*ZZZZ", type, sizeof(type), fields, sizeof(fields)));
    assert(!parseFrame("UNKNOWN|palang=1*0000", type, sizeof(type), fields, sizeof(fields)));

    printf("PROTOKOL FIRMWARE LULUS: %s\n", frame);
    return 0;
}
