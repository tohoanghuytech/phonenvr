/* hikcrypto – lớp chen giữa HCNetSDK và libcrypto.so.3 (OpenSSL 3 kèm SDK).
 *
 * Vì sao: libHCCore lấy RSA_generate_key_ex bằng dlsym từ libcrypto và một luồng nền của SDK sinh lại khoá RSA
 * định kỳ (~2 phút một lần). Dưới qemu mỗi lần sinh khoá chạy 100% một nhân trong 1–3 phút → trên PhoneNVR gần như
 * chiếm trọn một nhân liên tục. hikd đặt thư viện này làm NET_SDK_INIT_CFG_LIBEAY_PATH; mọi hàm khác rơi xuống
 * libcrypto.so.3 thật (DT_NEEDED), riêng RSA_generate_key_ex: lần đầu sinh thật (mỗi cỡ khoá + số mũ), các lần sau
 * trả bản sao khoá đã sinh trong cùng tiến trình. Khoá chỉ nằm trong RAM, không ghi ra đĩa.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <pthread.h>
#include <stdio.h>
#include <time.h>

typedef struct rsa_st RSA;
typedef struct bignum_st BIGNUM;
typedef struct bn_gencb_st BN_GENCB;

extern BIGNUM *BN_dup(const BIGNUM *);
extern int BN_cmp(const BIGNUM *, const BIGNUM *);
extern RSA *RSA_new(void);
extern void RSA_get0_key(const RSA *, const BIGNUM **, const BIGNUM **, const BIGNUM **);
extern void RSA_get0_factors(const RSA *, const BIGNUM **, const BIGNUM **);
extern void RSA_get0_crt_params(const RSA *, const BIGNUM **, const BIGNUM **, const BIGNUM **);
extern int RSA_set0_key(RSA *, BIGNUM *, BIGNUM *, BIGNUM *);
extern int RSA_set0_factors(RSA *, BIGNUM *, BIGNUM *);
extern int RSA_set0_crt_params(RSA *, BIGNUM *, BIGNUM *, BIGNUM *);

#define NCACHE 8
static struct { int bits; RSA *key; } cache[NCACHE];
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static int (*real_gen)(RSA *, int, BIGNUM *, BN_GENCB *);

static int copy_key(RSA *dst, const RSA *src) {
    const BIGNUM *n, *e, *d, *p, *q, *dp, *dq, *qi;
    RSA_get0_key(src, &n, &e, &d); RSA_get0_factors(src, &p, &q); RSA_get0_crt_params(src, &dp, &dq, &qi);
    if (!n || !e || !d || !p || !q || !dp || !dq || !qi) return 0;
    return RSA_set0_key(dst, BN_dup(n), BN_dup(e), BN_dup(d)) && RSA_set0_factors(dst, BN_dup(p), BN_dup(q)) &&
           RSA_set0_crt_params(dst, BN_dup(dp), BN_dup(dq), BN_dup(qi));
}

int RSA_generate_key_ex(RSA *rsa, int bits, BIGNUM *e, BN_GENCB *cb) {
    int i, r;
    struct timespec t0, t1;
    pthread_mutex_lock(&mu);
    if (!real_gen) real_gen = (int (*)(RSA *, int, BIGNUM *, BN_GENCB *))dlsym(RTLD_NEXT, "RSA_generate_key_ex");
    for (i = 0; i < NCACHE && cache[i].key; i++) {
        const BIGNUM *ce;
        RSA_get0_key(cache[i].key, 0, &ce, 0);
        if (cache[i].bits == bits && e && ce && BN_cmp(e, ce) == 0) {
            r = copy_key(rsa, cache[i].key);
            pthread_mutex_unlock(&mu);
            if (r) return 1;
            goto gen;
        }
    }
    pthread_mutex_unlock(&mu);
gen:
    if (!real_gen) return 0;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    r = real_gen(rsa, bits, e, cb);
    clock_gettime(CLOCK_MONOTONIC, &t1);
    fprintf(stderr, "hikcrypto: sinh khoá RSA %d bit: %s, %.1fs (lần sau dùng lại)\n", bits, r ? "ok" : "LỖI",
            (t1.tv_sec - t0.tv_sec) + (t1.tv_nsec - t0.tv_nsec) / 1e9);
    if (r == 1) {
        pthread_mutex_lock(&mu);
        for (i = 0; i < NCACHE; i++)
            if (!cache[i].key) {
                RSA *c = RSA_new();
                if (c && copy_key(c, rsa)) { cache[i].bits = bits; cache[i].key = c; }
                break;
            }
        pthread_mutex_unlock(&mu);
    }
    return r;
}
