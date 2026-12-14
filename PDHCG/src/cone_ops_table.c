#include <stddef.h>

#include "cone_kernel_ops.h"

#include "cone_launchers.h"

const cone_kernel_ops_t pdhcg_exp_cone_kernel_ops = {
    {launch_exp_thread_proj, NULL, NULL, NULL, NULL},
    {launch_exp_thread_proj_diag_q, NULL, NULL, NULL, NULL},
    {launch_exp_thread_dual, NULL, NULL, NULL, NULL},
};

const cone_kernel_ops_t pdhcg_power_cone_kernel_ops = {
    {launch_power_thread_proj, NULL, NULL, NULL, NULL},
    {launch_power_thread_proj_diag_q, NULL, NULL, NULL, NULL},
    {launch_power_thread_dual, NULL, NULL, NULL, NULL},
};

const cone_kernel_ops_t pdhcg_soc_cone_kernel_ops = {
    {
        launch_standard_thread_proj,
        launch_standard_warp_proj,
        launch_standard_block_proj,
        launch_standard_grid_proj,
        launch_standard_grid_weighted_proj,
    },
    {
        launch_standard_thread_proj_diag_q,
        launch_standard_block_proj_diag_q,
        launch_standard_block_proj_diag_q,
        launch_standard_grid_weighted_proj_diag_q,
        launch_standard_grid_weighted_proj_diag_q,
    },
    {
        launch_standard_thread_dual,
        launch_standard_warp_dual,
        launch_soc_block_mapping_dual,
        launch_standard_grid_dual,
        launch_soc_grid_mapping_dual,
    },
};

const cone_kernel_ops_t pdhcg_rsoc_cone_kernel_ops = {
    {
        launch_rotated_thread_proj,
        launch_rotated_warp_proj,
        launch_rotated_block_proj,
        launch_rotated_grid_proj,
        launch_rotated_grid_weighted_proj,
    },
    {
        launch_rotated_thread_proj_diag_q,
        launch_rotated_block_proj_diag_q,
        launch_rotated_block_proj_diag_q,
        launch_rotated_grid_weighted_proj_diag_q,
        launch_rotated_grid_weighted_proj_diag_q,
    },
    {
        launch_rotated_thread_dual,
        launch_rotated_warp_dual,
        launch_rsoc_block_mapping_dual,
        launch_rotated_grid_dual,
        launch_rsoc_grid_mapping_dual,
    },
};
