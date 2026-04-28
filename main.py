# main.py

# -*- coding: utf-8 -*-
"""
Created on Mon Mar  3 19:51:29 2025
@author: adria

This file contains the global configuration settings and parameters for the
network simulation. Modifying these values will alter the simulation's behavior
without needing to change the core logic.
"""

# Import functions from our modules
import io_handler as io
import traffic_generator as tg
import data_loader
import simulation_core as core
import ui_components # For the plot selection dialog
import visualization as vis
import reporting

# Import other necessary libraries
from tqdm import tqdm
import numpy as np

# %% ===================== SIMULATION PARAMETERS =====================

# --- Request validated simulation parameters from the user ---

t_sim = io.get_validated_input(
    prompt="Enter the simulation time (seconds): ",
    validation_func=lambda x: x > 0,
    error_message="Simulation time must be a positive number.",
    type_converter=float
)
print(f"Simulation time entered: {t_sim} seconds")

pb_gps_vlan = io.get_validated_input(
    prompt="Enter the VLAN for the PB GPS (positive number, or -1 for no VLAN): ",
    validation_func=lambda x: x > 0 or x == -1,
    error_message="VLAN must be a positive integer or -1.",
    type_converter=int
)
print(f"GPS VLAN on PB entered: {pb_gps_vlan}")

sb_gps_vlan = io.get_validated_input(
    prompt="Enter the VLAN for the SB GPS (positive number, or -1 for no VLAN): ",
    validation_func=lambda x: x > 0 or x == -1,
    error_message="VLAN must be a positive integer or -1.",
    type_converter=int
)
print(f"GPS VLAN on SB entered: {sb_gps_vlan}")

pb_gps_priority = io.get_validated_input("Enter the PTP priority for PB GPS packets (1-7): ", lambda x: 1 <= x <= 7, "Priority must be between 1 and 7.", int)
print(f"PTP Priority for PB entered: {pb_gps_priority}")

sb_gps_priority = io.get_validated_input("Enter the PTP priority for SB GPS packets (1-7): ", lambda x: 1 <= x <= 7, "Priority must be between 1 and 7.", int)
print(f"PTP Priority for SB entered: {sb_gps_priority}")

sv_sampling_frequency = io.get_validated_input("Enter the MUs sampling frequency in Hz (e.g., 4800, or 0 to skip): ", lambda x: x >= 0, "Frequency must be a non-negative number.", int)
print(f"SV sampling frequency entered: {sv_sampling_frequency} Hz")

# --- Seed for Random Number Generation ---
use_default_seed = input("\nUse default seed for reproducibility? (y/n): ").lower().strip()
if use_default_seed == 'y':
    simulation_seed = 42 # A default, fixed seed
    print(f"Using default seed: {simulation_seed}")
else:
    simulation_seed = io.get_validated_input(
        prompt="Enter a custom integer seed: ",
        validation_func=lambda x: isinstance(x, int), # Ensure it's an integer
        error_message="Please enter a valid integer.",
        type_converter=int
    )
    print(f"Using custom seed: {simulation_seed}")

# --- Number of simulation runs ---
n_runs = io.get_validated_input(
    prompt="Enter number of simulation runs (1 or more): ",
    validation_func=lambda x: x >= 1,
    error_message="Number of runs must be at least 1.",
    type_converter=int
)
print(f"Number of simulation runs: {n_runs}")
if n_runs > 1:
    print(f"  -> Each run uses seed {simulation_seed} + run_index (seeds {simulation_seed}–{simulation_seed + n_runs - 1}).")
    print(f"  -> An aggregate KPI file will be generated after all runs complete.")

# Ask user for the data loading mode
load_mode = input("\nLoad files from 'Inputs' folder automatically? (y/n): ").lower().strip()
use_default_folder = (load_mode == 'y')

# %% ===================== DATA LOADING =====================

sim_data = data_loader.load_all_data(use_default_folder=use_default_folder)

# %% ===================== FIXED SIMULATION PARAMETERS =====================

# These values can be modified by the user to change the simulation's behavior.
port_buffer_size = 4_000_000  # Size of input/output port buffers in bytes. (User configurable)
switch_processing_speed = 1e9  # Switch processing capacity in bits per second (bps). (User configurable)
equipment_processing_speed = 1e9 # Equipment processing capacity in bps. (User configurable)

# Pre-sort GOOSE faults once (fault_pointer resets each run)
if 'goose_faults_df' in sim_data:
    sim_data['goose_faults_df'] = sim_data['goose_faults_df'].sort_values("TIME (seconds)").reset_index(drop=True)

# Save a clean copy of faults to restore at the start of each run
original_faults_df = sim_data['goose_faults_df'].copy() if 'goose_faults_df' in sim_data else None

# Create quick-lookup dictionaries for GOOSE responses (same for all runs)
goose_responses_df = sim_data.get('goose_responses_df')
pb_response_actions = io.create_response_action_dict(goose_responses_df, 'PB')
sb_response_actions = io.create_response_action_dict(goose_responses_df, 'SB')

# Compute delta_t once — link speeds are fixed across runs.
# prepare_bus_data is called solely to extract highest_link_speed; the other
# returned structures are discarded here and rebuilt fresh inside each run.
_pb_speed, *_ = io.prepare_bus_data(sim_data.get('pb_switch_data'))
_sb_speed, *_ = io.prepare_bus_data(sim_data.get('sb_switch_data'))
overall_highest_speed = max(_pb_speed, _sb_speed)
if overall_highest_speed > 0:
    delta_t = (10 * 8) / (overall_highest_speed * 1e6)
    print(f"\nOverall highest link speed: {overall_highest_speed} Mbps. Calculated delta_t: {delta_t:.2e} s")
else:
    delta_t = 1e-7
    print("\nWarning: No link speeds found. Using default delta_t.")
total_steps = int(t_sim / delta_t)

# %% ===================== MULTI-RUN SIMULATION LOOP =====================

# Collect per-run KPI results for the aggregate report
all_pb_kpis = []
all_sb_kpis = []

for run_idx in range(n_runs):
    run_seed = simulation_seed + run_idx
    np.random.seed(run_seed)
    run_label = f"run_{run_idx + 1}"

    print(f"\n{'='*60}")
    print(f"Run {run_idx + 1}/{n_runs} | Seed: {run_seed}")
    print(f"{'='*60}")

    # Restore faults dataframe to its original sorted state for this run
    if original_faults_df is not None:
        sim_data['goose_faults_df'] = original_faults_df.copy()

    # --- VARIABLE INITIALIZATION (fresh data structures per run) ---

    pb_equipment_packets      = io.initialize_dict_by_equipment(sim_data['pb_switch_data'], [])  # Packets generated by each equipment.
    pb_arrived_packets        = io.initialize_dict_by_equipment(sim_data['pb_switch_data'], [])  # Packets that have arrived at their final destination.
    pb_input_port_packets     = io.initialize_dict_by_equipment_and_priority(sim_data['pb_switch_data'], [])  # Packets waiting at input ports, organized by priority at the switch.
    pb_input_port_queue_log   = io.initialize_dict_by_equipment(sim_data['pb_switch_data'], [[0]*9]) # Log of input port queue size over time at the switch.
    pb_output_port_queue_log  = io.initialize_dict_by_equipment(sim_data['pb_switch_data'], [[0]*9]) # Log of output port queue size over time at the switch.
    pb_output_port_packets    = io.initialize_dict_by_equipment_and_priority(sim_data['pb_switch_data'], []) # Packets waiting at output ports, organized by priority at the switch.
    pb_lost_packets_input     = io.initialize_dict_by_equipment(sim_data['pb_switch_data'], [])  # Packets lost at input ports due to buffer overflow at the switch.
    pb_lost_packets_output    = io.initialize_dict_by_equipment(sim_data['pb_switch_data'], [])  # Packets lost at output ports due to buffer overflow at the switch.
    pb_link_free_time         = io.initialize_dict_by_equipment(sim_data['pb_switch_data'], [0, 0]) # [input_link_free_time, output_link_free_time]
    pb_input_link_throughput  = io.initialize_dict_by_equipment(sim_data['pb_switch_data'], [[0]*4]) # Throughput log for input links.
    pb_output_link_throughput = io.initialize_dict_by_equipment(sim_data['pb_switch_data'], [[0]*4]) # Throughput log for output links.
    pb_loop_dropped_packets   = io.initialize_dict_by_equipment(sim_data['pb_switch_data'], [])  # Packets dropped to prevent loops.
    pb_input_link_delays      = io.initialize_dict_by_equipment(sim_data['pb_switch_data'], [])  # Delays registered at input links.
    pb_output_link_delays     = io.initialize_dict_by_equipment(sim_data['pb_switch_data'], [])  # Delays registered at output links.
    pb_input_buffer_sizes     = io.initialize_dict_by_equipment(sim_data['pb_switch_data'], 0)    # Current size of input port buffers.
    pb_buffer_sizes           = io.initialize_dict_by_equipment(sim_data['pb_switch_data'], 0)    # Current size of output port buffers.

    sb_equipment_packets      = io.initialize_dict_by_equipment(sim_data['sb_switch_data'], [])
    sb_arrived_packets        = io.initialize_dict_by_equipment(sim_data['sb_switch_data'], [])
    sb_input_port_packets     = io.initialize_dict_by_equipment_and_priority(sim_data['sb_switch_data'], [])
    sb_input_port_queue_log   = io.initialize_dict_by_equipment(sim_data['sb_switch_data'], [[0]*9])
    sb_output_port_queue_log  = io.initialize_dict_by_equipment(sim_data['sb_switch_data'], [[0]*9])
    sb_output_port_packets    = io.initialize_dict_by_equipment_and_priority(sim_data['sb_switch_data'], [])
    sb_lost_packets_input     = io.initialize_dict_by_equipment(sim_data['sb_switch_data'], [])
    sb_lost_packets_output    = io.initialize_dict_by_equipment(sim_data['sb_switch_data'], [])
    sb_link_free_time         = io.initialize_dict_by_equipment(sim_data['sb_switch_data'], [0, 0])
    sb_input_link_throughput  = io.initialize_dict_by_equipment(sim_data['sb_switch_data'], [[0]*4])
    sb_output_link_throughput = io.initialize_dict_by_equipment(sim_data['sb_switch_data'], [[0]*4])
    sb_loop_dropped_packets   = io.initialize_dict_by_equipment(sim_data['sb_switch_data'], [])
    sb_input_link_delays      = io.initialize_dict_by_equipment(sim_data['sb_switch_data'], [])
    sb_output_link_delays     = io.initialize_dict_by_equipment(sim_data['sb_switch_data'], [])
    sb_input_buffer_sizes     = io.initialize_dict_by_equipment(sim_data['sb_switch_data'], 0)
    sb_buffer_sizes           = io.initialize_dict_by_equipment(sim_data['sb_switch_data'], 0)

    # --- INITIAL TRAFFIC GENERATION (uses seed, must run per-run) ---

    if sv_sampling_frequency > 0:
        print("\nGenerating SV traffic...")
        tg.generate_sv_packets(sim_data['sv_traffic_df'], pb_equipment_packets, t_sim, frequency_hz=sv_sampling_frequency)

    pb_dest_goose_info = {}
    pb_source_goose_info = {}

    tg.generate_goose_packets(
        goose_flows_df=sim_data['goose_pb_traffic_df'],
        packets_dict=pb_equipment_packets,
        dest_flow_info=pb_dest_goose_info,
        source_flow_info=pb_source_goose_info,
        simulation_time=t_sim
    )

    sb_dest_goose_info = {}
    sb_source_goose_info = {}

    tg.generate_goose_packets(
        goose_flows_df=sim_data['goose_sb_traffic_df'],
        packets_dict=sb_equipment_packets,
        dest_flow_info=sb_dest_goose_info,
        source_flow_info=sb_source_goose_info,
        simulation_time=t_sim
    )

    tg.generate_ptp_packets(t_sim, pb_gps_vlan, pb_gps_priority, pb_equipment_packets)
    tg.generate_ptp_packets(t_sim, sb_gps_vlan, sb_gps_priority, sb_equipment_packets, bus_suffix="_SB")

    # --- SIMULATION PREPARATION (fresh logs per run) ---

    pb_highest_link_speed, pb_switch_queue_log, pb_switch_processing_log, pb_switch_names, pb_equipment_info = \
        io.prepare_bus_data(sim_data.get('pb_switch_data'))

    sb_highest_link_speed, sb_switch_queue_log, sb_switch_processing_log, sb_switch_names, sb_equipment_info = \
        io.prepare_bus_data(sim_data.get('sb_switch_data'))

    # Initialize switch free time trackers for both buses.
    pb_switch_free_time = [0] * sim_data.get('pb_switch_count', 0)
    sb_switch_free_time = [0] * sim_data.get('sb_switch_count', 0)

    # Reset fault pointer for this run
    fault_pointer = 0

    # --- MAIN SIMULATION LOOP ---

    # Cache constant-per-run values as locals to avoid repeated dict lookups
    # inside the hot loop (~1.25 billion iterations at 1 Gbps / 10 s).
    pb_switch_count  = sim_data.get('pb_switch_count', 0)
    sb_switch_count  = sim_data.get('sb_switch_count', 0)
    pb_vlan_table    = sim_data.get('pb_vlan_table', {})
    sb_vlan_table    = sim_data.get('sb_vlan_table', {})
    pb_goose_df      = sim_data.get('goose_pb_traffic_df')
    sb_goose_df      = sim_data.get('goose_sb_traffic_df')

    current_time = delta_t
    print("\n--- Starting Main Simulation Loop ---")

    with tqdm(total=total_steps, desc="Simulation Progress", unit="step") as pbar:
        while current_time <= t_sim:
            # --- PB and SB Processing ---
            for equipment in pb_arrived_packets:
                if (pb_arrived_packets[equipment] and pb_arrived_packets[equipment][-1][-1] <= current_time and pb_arrived_packets[equipment][-1][4] == "GOOSE"):
                    core.process_goose_logic(equipment, pb_arrived_packets, pb_dest_goose_info, pb_response_actions, pb_goose_df, sb_goose_df, pb_source_goose_info, sb_source_goose_info, pb_equipment_packets, sb_equipment_packets, current_time, equipment_processing_speed, t_sim)
            for equipment in sb_arrived_packets:
                if (sb_arrived_packets[equipment] and sb_arrived_packets[equipment][-1][-1] <= current_time and sb_arrived_packets[equipment][-1][4] == "GOOSE"):
                    core.process_goose_logic(equipment, sb_arrived_packets, sb_dest_goose_info, sb_response_actions, pb_goose_df, sb_goose_df, pb_source_goose_info, sb_source_goose_info, pb_equipment_packets, sb_equipment_packets, current_time, equipment_processing_speed, t_sim)

            core.process_output_port_overflow(pb_output_port_packets, pb_lost_packets_output, port_buffer_size, pb_buffer_sizes, pb_output_port_queue_log, current_time)
            core.process_output_port_overflow(sb_output_port_packets, sb_lost_packets_output, port_buffer_size, sb_buffer_sizes, sb_output_port_queue_log, current_time)

            core.process_output_queues(pb_output_port_packets, pb_link_free_time, pb_equipment_info, pb_output_link_throughput, pb_arrived_packets, pb_output_link_delays, pb_input_link_throughput, pb_input_link_delays, pb_input_port_packets, pb_input_port_queue_log, pb_output_port_queue_log, pb_switch_queue_log, pb_switch_names, pb_loop_dropped_packets, current_time, pb_buffer_sizes)
            core.process_output_queues(sb_output_port_packets, sb_link_free_time, sb_equipment_info, sb_output_link_throughput, sb_arrived_packets, sb_output_link_delays, sb_input_link_throughput, sb_input_link_delays, sb_input_port_packets, sb_input_port_queue_log, sb_output_port_queue_log, sb_switch_queue_log, sb_switch_names, sb_loop_dropped_packets, current_time, sb_buffer_sizes)

            pb_ready_packets = core.process_input_queues(pb_input_port_packets, pb_lost_packets_input, port_buffer_size, pb_equipment_info, pb_switch_count, current_time, pb_input_buffer_sizes, pb_input_port_queue_log)
            sb_ready_packets = core.process_input_queues(sb_input_port_packets, sb_lost_packets_input, port_buffer_size, sb_equipment_info, sb_switch_count, current_time, sb_input_buffer_sizes, sb_input_port_queue_log)

            core.process_switch_forwarding(pb_ready_packets, pb_input_port_packets, pb_output_port_packets, pb_input_port_queue_log, pb_output_port_queue_log, pb_switch_queue_log, pb_switch_processing_log, pb_switch_free_time, pb_equipment_info, pb_switch_names, pb_vlan_table, current_time, switch_processing_speed, pb_buffer_sizes, pb_input_buffer_sizes)
            core.process_switch_forwarding(sb_ready_packets, sb_input_port_packets, sb_output_port_packets, sb_input_port_queue_log, sb_output_port_queue_log, sb_switch_queue_log, sb_switch_processing_log, sb_switch_free_time, sb_equipment_info, sb_switch_names, sb_vlan_table, current_time, switch_processing_speed, sb_buffer_sizes, sb_input_buffer_sizes)

            core.process_equipment_to_port(pb_equipment_packets, pb_link_free_time, pb_equipment_info, pb_switch_names, pb_input_link_throughput, pb_input_port_packets, pb_input_port_queue_log, pb_switch_queue_log, pb_input_link_delays, current_time, pb_input_buffer_sizes)
            core.process_equipment_to_port(sb_equipment_packets, sb_link_free_time, sb_equipment_info, sb_switch_names, sb_input_link_throughput, sb_input_port_packets, sb_input_port_queue_log, sb_switch_queue_log, sb_input_link_delays, current_time, sb_input_buffer_sizes)

            # --- Global Fault Processing ---
            sim_data['goose_faults_df'], fault_pointer = core.process_faults(
                sim_data.get('goose_faults_df'), delta_t, current_time, t_sim,
                pb_equipment_packets, pb_goose_df, pb_source_goose_info,
                sb_equipment_packets, sb_goose_df, sb_source_goose_info,
                fault_pointer
            )

            # Advance simulation time
            current_time += delta_t
            pbar.update(1)

    # --- KPI CALCULATION AND ANALYSIS (per run) ---

    pb_traffic_dfs = {
        'sv': sim_data.get('sv_traffic_df'),
        'goose_pb': sim_data.get('goose_pb_traffic_df')
    }
    pb_kpi_result = reporting.calculate_and_save_kpis(
        'PB', t_sim, pb_equipment_info, pb_switch_names,
        pb_input_link_throughput, pb_input_link_delays, pb_output_link_throughput, pb_output_link_delays,
        pb_switch_processing_log, pb_switch_queue_log, pb_input_port_queue_log, pb_output_port_queue_log,
        pb_arrived_packets, pb_lost_packets_input, pb_lost_packets_output, pb_traffic_dfs,
        run_label=run_label
    )

    sb_traffic_dfs = {
        'goose_sb': sim_data.get('goose_sb_traffic_df')
    }
    sb_kpi_result = reporting.calculate_and_save_kpis(
        'SB', t_sim, sb_equipment_info, sb_switch_names,
        sb_input_link_throughput, sb_input_link_delays, sb_output_link_throughput, sb_output_link_delays,
        sb_switch_processing_log, sb_switch_queue_log, sb_input_port_queue_log, sb_output_port_queue_log,
        sb_arrived_packets, sb_lost_packets_input, sb_lost_packets_output, sb_traffic_dfs,
        run_label=run_label
    )

    all_pb_kpis.append(pb_kpi_result)
    all_sb_kpis.append(sb_kpi_result)

    # Unpack for use in optional visualization steps (last run's values are used)
    th_in_pb, delay_in_pb, th_out_pb, delay_out_pb, pb_flow_kpis, pb_proc_time, pb_lost_by_flow = pb_kpi_result
    th_in_sb, delay_in_sb, th_out_sb, delay_out_sb, sb_flow_kpis, sb_proc_time, sb_lost_by_flow = sb_kpi_result

# %% ===================== AGGREGATE KPI EXPORT =====================

if n_runs > 1:
    reporting.save_aggregate_kpis('PB', all_pb_kpis, simulation_seed)
    reporting.save_aggregate_kpis('SB', all_sb_kpis, simulation_seed)

# %% ===================== DETAILED PLOT GENERATION (OPTIONAL) =====================
# NOTE: All visualization below uses data from the LAST completed run only.
# For multi-run scenarios (n_runs > 1), aggregate statistics are in
# Results/KPIs_{bus}_aggregate.xlsx.

plot_choice = input("\nDo you want to generate detailed plots for specific links and ports? (y/n): ").lower().strip()
if plot_choice == 'y':
    print("Opening plot selection window...")
    selected_links, selected_metrics = ui_components.PlotSelectionDialog.run_dialog(
        pb_equipment_info, sb_equipment_info, pb_switch_names, sb_switch_names
    )
    if selected_links and selected_metrics:
        print(f"Generating plots for {len(selected_links)} selected links...")
        reporting.plot_selected_kpis(
            selected_links, selected_metrics,
            pb_arrived_packets, sb_arrived_packets,
            pb_input_port_queue_log, sb_input_port_queue_log, # Correct
            pb_output_port_queue_log, sb_output_port_queue_log, # Correct
            pb_input_link_throughput, sb_input_link_throughput, # Correct
            pb_output_link_throughput, sb_output_link_throughput, # Correct
            t_sim,
            pb_equipment_info,
            sb_equipment_info
        )

plot_flow_choice = input("\nDo you want to generate detailed plots for specific flows? (y/n): ").lower().strip()
if plot_flow_choice == 'y':
    print("Opening flow selection window...")
    selected_flows, selected_metrics = ui_components.FlowPlotSelectionDialog.run_dialog(
        pb_arrived_packets, sb_arrived_packets
    )
    if selected_flows:
        reporting.plot_selected_flows(
            selected_flows, selected_metrics, t_sim,
            pb_arrived_packets, sb_arrived_packets,
            pb_lost_by_flow, sb_lost_by_flow
        )


# %% ===================== 3D NETWORK VISUALIZATION =====================

plot_3d_choice = input("\nDo you want to display the 3D network graph? (y/n): ").lower().strip()
if plot_3d_choice == 'y':
    print("\n--- Generating Unified 3D Network Visualization ---")

    # Visualize the complete, interconnected network topology in a single plot
    vis.create_unified_network_visualization(
        pb_equipment_info, sim_data.get('pb_switch_data', {}),
        sb_equipment_info, sim_data.get('sb_switch_data', {}),
        pb_equipment_packets, sb_equipment_packets,
        # Pass throughput data for link coloring
        th_in_pb, th_out_pb,
        th_in_sb, th_out_sb,
        # Pass delay data for node coloring
        delay_out_pb, delay_out_sb
    )
