#include <math.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>

#include <cuda_runtime.h>

#include "cusolverDn.h"

struct cusolverDnContext
{
    int unused;
};

struct syevjInfo
{
    double tolerance;
    int max_sweeps;
    int sort_eig;
};

cusolverStatus_t cusolverDnCreate(cusolverDnHandle_t *handle)
{
    if (!handle)
        return CUSOLVER_STATUS_INVALID_VALUE;
    *handle = (cusolverDnHandle_t)calloc(1, sizeof(**handle));
    return *handle ? CUSOLVER_STATUS_SUCCESS : CUSOLVER_STATUS_ALLOC_FAILED;
}

cusolverStatus_t cusolverDnDestroy(cusolverDnHandle_t handle)
{
    free(handle);
    return CUSOLVER_STATUS_SUCCESS;
}

cusolverStatus_t cusolverDnCreateSyevjInfo(syevjInfo_t *info)
{
    if (!info)
        return CUSOLVER_STATUS_INVALID_VALUE;
    *info = (syevjInfo_t)calloc(1, sizeof(**info));
    if (!*info)
        return CUSOLVER_STATUS_ALLOC_FAILED;
    (*info)->tolerance = 0.0;
    (*info)->max_sweeps = 100;
    (*info)->sort_eig = 1;
    return CUSOLVER_STATUS_SUCCESS;
}

cusolverStatus_t cusolverDnDestroySyevjInfo(syevjInfo_t info)
{
    free(info);
    return CUSOLVER_STATUS_SUCCESS;
}

cusolverStatus_t cusolverDnXsyevjSetTolerance(syevjInfo_t info, double tolerance)
{
    if (!info)
        return CUSOLVER_STATUS_INVALID_VALUE;
    info->tolerance = tolerance;
    return CUSOLVER_STATUS_SUCCESS;
}

cusolverStatus_t cusolverDnXsyevjSetMaxSweeps(syevjInfo_t info, int max_sweeps)
{
    if (!info)
        return CUSOLVER_STATUS_INVALID_VALUE;
    info->max_sweeps = max_sweeps;
    return CUSOLVER_STATUS_SUCCESS;
}

cusolverStatus_t cusolverDnXsyevjSetSortEig(syevjInfo_t info, int sort_eig)
{
    if (!info)
        return CUSOLVER_STATUS_INVALID_VALUE;
    info->sort_eig = sort_eig;
    return CUSOLVER_STATUS_SUCCESS;
}

static void jacobi_syev(double *A, int n, int lda, int lower, int vectors, double *W)
{
    double *S = (double *)calloc((size_t)n * (size_t)n, sizeof(double));
    double *V = (double *)calloc((size_t)n * (size_t)n, sizeof(double));
    for (int col = 0; col < n; ++col)
    {
        V[col + col * n] = 1.0;
        for (int row = 0; row < n; ++row)
        {
            int stored = lower ? row >= col : row <= col;
            if (!stored)
                continue;
            double value = A[row + col * lda];
            S[row + col * n] = value;
            S[col + row * n] = value;
        }
    }

    for (int sweep = 0; sweep < 60; ++sweep)
    {
        double off = 0.0;
        for (int p = 0; p < n; ++p)
            for (int q = p + 1; q < n; ++q)
                off += fabs(S[p + q * n]);
        if (off == 0.0)
            break;

        for (int p = 0; p < n; ++p)
        {
            for (int q = p + 1; q < n; ++q)
            {
                double app = S[p + p * n];
                double aqq = S[q + q * n];
                double apq = S[p + q * n];
                if (fabs(apq) <= 1e-15 * (fabs(app) + fabs(aqq) + 1.0))
                {
                    S[p + q * n] = 0.0;
                    S[q + p * n] = 0.0;
                    continue;
                }
                double tau = (aqq - app) / (2.0 * apq);
                double t = (tau >= 0.0 ? 1.0 : -1.0) / (fabs(tau) + sqrt(1.0 + tau * tau));
                double c = 1.0 / sqrt(1.0 + t * t);
                double s = t * c;

                for (int i = 0; i < n; ++i)
                {
                    if (i == p || i == q)
                        continue;
                    double aip = c * S[i + p * n] - s * S[i + q * n];
                    double aiq = s * S[i + p * n] + c * S[i + q * n];
                    S[i + p * n] = S[p + i * n] = aip;
                    S[i + q * n] = S[q + i * n] = aiq;
                }
                if (vectors)
                {
                    for (int i = 0; i < n; ++i)
                    {
                        double vip = c * V[i + p * n] - s * V[i + q * n];
                        double viq = s * V[i + p * n] + c * V[i + q * n];
                        V[i + p * n] = vip;
                        V[i + q * n] = viq;
                    }
                }
                S[p + p * n] = c * c * app - 2.0 * s * c * apq + s * s * aqq;
                S[q + q * n] = s * s * app + 2.0 * s * c * apq + c * c * aqq;
                S[p + q * n] = S[q + p * n] = 0.0;
            }
        }
    }

    for (int i = 0; i < n; ++i)
        W[i] = S[i + i * n];
    for (int i = 0; i < n; ++i)
    {
        int best = i;
        for (int j = i + 1; j < n; ++j)
            if (W[j] < W[best])
                best = j;
        if (best == i)
            continue;
        double tmp = W[i];
        W[i] = W[best];
        W[best] = tmp;
        for (int row = 0; row < n; ++row)
        {
            tmp = V[row + i * n];
            V[row + i * n] = V[row + best * n];
            V[row + best * n] = tmp;
        }
    }

    if (vectors)
    {
        for (int col = 0; col < n; ++col)
            for (int row = 0; row < n; ++row)
                A[row + col * lda] = V[row + col * n];
    }
    free(S);
    free(V);
}

static cusolverStatus_t syev_one(cusolverEigMode_t jobz,
                                 cublasFillMode_t uplo,
                                 int n,
                                 double *A,
                                 int lda,
                                 double *W,
                                 int *devInfo)
{
    if (n < 0 || lda < n || !A || !W)
        return CUSOLVER_STATUS_INVALID_VALUE;
    double *host_a = (double *)malloc((size_t)lda * (size_t)n * sizeof(double));
    double *host_w = (double *)malloc((size_t)n * sizeof(double));
    if (!host_a || !host_w)
    {
        free(host_a);
        free(host_w);
        return CUSOLVER_STATUS_ALLOC_FAILED;
    }
    if (cudaMemcpy(host_a, A, (size_t)lda * (size_t)n * sizeof(double), cudaMemcpyDeviceToHost) != cudaSuccess)
    {
        free(host_a);
        free(host_w);
        return CUSOLVER_STATUS_INTERNAL_ERROR;
    }
    jacobi_syev(host_a, n, lda, uplo == CUBLAS_FILL_MODE_LOWER, jobz == CUSOLVER_EIG_MODE_VECTOR, host_w);
    if (cudaMemcpy(A, host_a, (size_t)lda * (size_t)n * sizeof(double), cudaMemcpyHostToDevice) != cudaSuccess ||
        cudaMemcpy(W, host_w, (size_t)n * sizeof(double), cudaMemcpyHostToDevice) != cudaSuccess)
    {
        free(host_a);
        free(host_w);
        return CUSOLVER_STATUS_INTERNAL_ERROR;
    }
    if (devInfo)
    {
        int zero = 0;
        if (cudaMemcpy(devInfo, &zero, sizeof(int), cudaMemcpyHostToDevice) != cudaSuccess)
        {
            free(host_a);
            free(host_w);
            return CUSOLVER_STATUS_INTERNAL_ERROR;
        }
    }
    free(host_a);
    free(host_w);
    return CUSOLVER_STATUS_SUCCESS;
}

cusolverStatus_t cusolverDnDsyevd_bufferSize(cusolverDnHandle_t handle,
                                             cusolverEigMode_t jobz,
                                             cublasFillMode_t uplo,
                                             int n,
                                             const double *A,
                                             int lda,
                                             const double *W,
                                             int *lwork)
{
    (void)handle;
    (void)jobz;
    (void)uplo;
    (void)n;
    (void)A;
    (void)lda;
    (void)W;
    if (!lwork)
        return CUSOLVER_STATUS_INVALID_VALUE;
    *lwork = 1;
    return CUSOLVER_STATUS_SUCCESS;
}

cusolverStatus_t cusolverDnDsyevd(cusolverDnHandle_t handle,
                                  cusolverEigMode_t jobz,
                                  cublasFillMode_t uplo,
                                  int n,
                                  double *A,
                                  int lda,
                                  double *W,
                                  double *work,
                                  int lwork,
                                  int *devInfo)
{
    (void)handle;
    (void)work;
    (void)lwork;
    return syev_one(jobz, uplo, n, A, lda, W, devInfo);
}

cusolverStatus_t cusolverDnDsyevjBatched_bufferSize(cusolverDnHandle_t handle,
                                                    cusolverEigMode_t jobz,
                                                    cublasFillMode_t uplo,
                                                    int n,
                                                    const double *A,
                                                    int lda,
                                                    const double *W,
                                                    int *lwork,
                                                    syevjInfo_t params,
                                                    int batchSize)
{
    (void)handle;
    (void)jobz;
    (void)uplo;
    (void)n;
    (void)A;
    (void)lda;
    (void)W;
    (void)params;
    (void)batchSize;
    if (!lwork)
        return CUSOLVER_STATUS_INVALID_VALUE;
    *lwork = 1;
    return CUSOLVER_STATUS_SUCCESS;
}

cusolverStatus_t cusolverDnDsyevjBatched(cusolverDnHandle_t handle,
                                         cusolverEigMode_t jobz,
                                         cublasFillMode_t uplo,
                                         int n,
                                         double *A,
                                         int lda,
                                         double *W,
                                         double *work,
                                         int lwork,
                                         int *info,
                                         syevjInfo_t params,
                                         int batchSize)
{
    (void)handle;
    (void)work;
    (void)lwork;
    (void)params;
    if (batchSize < 0 || n < 0 || lda < n)
        return CUSOLVER_STATUS_INVALID_VALUE;
    size_t stride = (size_t)lda * (size_t)n;
    for (int batch = 0; batch < batchSize; ++batch)
    {
        cusolverStatus_t status = syev_one(jobz,
                                           uplo,
                                           n,
                                           A + batch * stride,
                                           lda,
                                           W + (size_t)batch * (size_t)n,
                                           info ? info + batch : NULL);
        if (status != CUSOLVER_STATUS_SUCCESS)
            return status;
    }
    return CUSOLVER_STATUS_SUCCESS;
}
