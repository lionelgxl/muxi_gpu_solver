#pragma once

#ifdef __cplusplus
extern "C"
{
#endif

void launch_exp_thread_proj(double *, const double *, double *, const int *, const int *, const double *, const char *, int);
void launch_exp_thread_dual(double *, double *, const double *, const double *, const double *, const double *, double *,
                            const int *, const int *, const double *, const char *, int);
void launch_exp_thread_proj_diag_q(double *, double *, const double *, const double *, const double *, double, double *,
                                   const int *, const int *, const double *, const char *, int);

void launch_power_thread_proj(double *, const double *, double *, const int *, const int *, const double *, const char *, int);
void launch_power_thread_dual(double *, double *, const double *, const double *, const double *, const double *, double *,
                              const int *, const int *, const double *, const char *, int);
void launch_power_thread_proj_diag_q(double *, double *, const double *, const double *, const double *, double, double *,
                                     const int *, const int *, const double *, const char *, int);

void launch_standard_thread_proj(double *, const double *, double *, const int *, const int *, const double *, const char *, int);
void launch_standard_warp_proj(double *, const double *, double *, const int *, const int *, const double *, const char *, int);
void launch_standard_block_proj(double *, const double *, double *, const int *, const int *, const double *, const char *, int);
void launch_standard_grid_proj(double *, const double *, double *, const int *, const int *, const double *, const char *, int);
void launch_standard_grid_weighted_proj(double *, const double *, double *, const int *, const int *, const double *, const char *, int);
void launch_standard_thread_proj_diag_q(double *, double *, const double *, const double *, const double *, double, double *,
                                        const int *, const int *, const double *, const char *, int);
void launch_standard_block_proj_diag_q(double *, double *, const double *, const double *, const double *, double, double *,
                                       const int *, const int *, const double *, const char *, int);
void launch_standard_grid_weighted_proj_diag_q(double *, double *, const double *, const double *, const double *, double,
                                               double *, const int *, const int *, const double *, const char *, int);
void launch_standard_thread_dual(double *, double *, const double *, const double *, const double *, const double *, double *,
                                 const int *, const int *, const double *, const char *, int);
void launch_standard_warp_dual(double *, double *, const double *, const double *, const double *, const double *, double *,
                               const int *, const int *, const double *, const char *, int);
void launch_standard_grid_dual(double *, double *, const double *, const double *, const double *, const double *, double *,
                               const int *, const int *, const double *, const char *, int);
void launch_soc_block_mapping_dual(double *, double *, const double *, const double *, const double *, const double *, double *,
                                   const int *, const int *, const double *, const char *, int);
void launch_soc_grid_mapping_dual(double *, double *, const double *, const double *, const double *, const double *, double *,
                                  const int *, const int *, const double *, const char *, int);

void launch_rotated_thread_proj(double *, const double *, double *, const int *, const int *, const double *, const char *, int);
void launch_rotated_warp_proj(double *, const double *, double *, const int *, const int *, const double *, const char *, int);
void launch_rotated_block_proj(double *, const double *, double *, const int *, const int *, const double *, const char *, int);
void launch_rotated_grid_proj(double *, const double *, double *, const int *, const int *, const double *, const char *, int);
void launch_rotated_grid_weighted_proj(double *, const double *, double *, const int *, const int *, const double *, const char *, int);
void launch_rotated_thread_proj_diag_q(double *, double *, const double *, const double *, const double *, double, double *,
                                       const int *, const int *, const double *, const char *, int);
void launch_rotated_block_proj_diag_q(double *, double *, const double *, const double *, const double *, double, double *,
                                      const int *, const int *, const double *, const char *, int);
void launch_rotated_grid_weighted_proj_diag_q(double *, double *, const double *, const double *, const double *, double,
                                              double *, const int *, const int *, const double *, const char *, int);
void launch_rotated_thread_dual(double *, double *, const double *, const double *, const double *, const double *, double *,
                                const int *, const int *, const double *, const char *, int);
void launch_rotated_warp_dual(double *, double *, const double *, const double *, const double *, const double *, double *,
                              const int *, const int *, const double *, const char *, int);
void launch_rotated_grid_dual(double *, double *, const double *, const double *, const double *, const double *, double *,
                              const int *, const int *, const double *, const char *, int);
void launch_rsoc_block_mapping_dual(double *, double *, const double *, const double *, const double *, const double *, double *,
                                    const int *, const int *, const double *, const char *, int);
void launch_rsoc_grid_mapping_dual(double *, double *, const double *, const double *, const double *, const double *, double *,
                                   const int *, const int *, const double *, const char *, int);

#ifdef __cplusplus
}
#endif
