# data_loader.py

import sys
import os
import io_handler as io

def load_all_data(use_default_folder=False):
    """
    Manages the entire data loading process for the simulation.
    It prompts the user to select various Excel files for configuration
    and returns all the data in a structured dictionary.

    Args:
        use_default_folder (bool): If True, loads files from the 'inputs'
                                   folder automatically. Otherwise, prompts
                                   the user to select each file.
    """
    print("--- Starting Data Loading Process ---")
    simulation_data = {}
    INPUTS_DIR = 'Inputs'

    # Define standard filenames for automatic loading
    DEFAULT_FILES = {
        'pb_switches': 'pb_switches.xlsx',
        'sb_switches': 'sb_switches.xlsx',
        'pb_vlans': 'pb_vlans.xlsx',
        'sb_vlans': 'sb_vlans.xlsx',
        'sv_traffic': 'sv_traffic.xlsx',
        'goose_pb_traffic': 'goose_pb_traffic.xlsx',
        'goose_sb_traffic': 'goose_sb_traffic.xlsx',
        'goose_faults': 'goose_faults.xlsx',
        'goose_responses': 'goose_responses.xlsx',
    }

    def get_file_path(file_key, title):
        if use_default_folder:
            return os.path.join(INPUTS_DIR, DEFAULT_FILES[file_key])
        return io.select_excel_file(title)

    # Load PB switch data
    pb_switches_file = get_file_path('pb_switches', "Select the Excel file for PB Switches ports")
    if pb_switches_file and os.path.exists(pb_switches_file):
        try:
            count, data, links = io.process_switch_excel(pb_switches_file)
            simulation_data['pb_switch_count'] = count
            simulation_data['pb_switch_data'] = data
            simulation_data['pb_trunk_links'] = links
            simulation_data['pb_switch_names'] = list(data.keys())
            print(f"\nSuccessfully loaded {count} PB switches.")
        except Exception as e:
            print(f"An error occurred while loading PB switch data: {e}")
            if use_default_folder: print(f"File not found: {pb_switches_file}")
            sys.exit(1) # This is a critical file

    # Load SB switch data
    sb_switches_file = get_file_path('sb_switches', "Select the Excel file for SB Switches ports")
    if sb_switches_file and os.path.exists(sb_switches_file):
        try:
            count, data, links = io.process_switch_excel(sb_switches_file)
            simulation_data['sb_switch_count'] = count
            simulation_data['sb_switch_data'] = data
            simulation_data['sb_trunk_links'] = links
            simulation_data['sb_switch_names'] = list(data.keys())
            print(f"Successfully loaded {count} SB switches.")
        except Exception as e:
            print(f"An error occurred while loading SB switch data: {e}")
            if use_default_folder: print(f"File not found: {sb_switches_file}")
            sys.exit(1) # This is a critical file

    # Load PB VLAN data
    pb_vlans_file = get_file_path('pb_vlans', "Select the Excel file for PB VLANs")
    if pb_vlans_file and os.path.exists(pb_vlans_file):
        try:
            pb_vlan_table = io.load_vlans(pb_vlans_file, simulation_data.get('pb_switch_count', 0))
            simulation_data['pb_vlan_table'] = pb_vlan_table
            print("Successfully loaded PB VLANs.")
        except Exception as e:
            print(f"An error occurred while loading PB VLANs: {e}")
    else:
        print("\nSkipping PB VLANs file.")

    # Load SB VLAN data
    sb_vlans_file = get_file_path('sb_vlans', "Select the Excel file for SB VLANs")
    if sb_vlans_file and os.path.exists(sb_vlans_file):
        try:
            sb_vlan_table = io.load_vlans(sb_vlans_file, simulation_data.get('sb_switch_count', 0))
            simulation_data['sb_vlan_table'] = sb_vlan_table
            print("Successfully loaded SB VLANs.")
        except Exception as e:
            print(f"An error occurred while loading SB VLANs: {e}")
    else:
        print("Skipping SB VLANs file.")

    # Load SV traffic data
    sv_traffic_file = get_file_path('sv_traffic', "Select the Excel file for SV traffic")
    if sv_traffic_file and os.path.exists(sv_traffic_file):
        try:
            simulation_data['sv_traffic_df'] = io.process_traffic_file(sv_traffic_file)
            print("Successfully loaded SV traffic data.")
        except Exception as e:
            print(f"An error occurred while loading SV traffic: {e}")
    else:
        print("Skipping SV traffic file.")

    # Load GOOSE PB traffic data
    goose_pb_traffic_file = get_file_path('goose_pb_traffic', "Select the Excel file for PB GOOSE traffic")
    if goose_pb_traffic_file and os.path.exists(goose_pb_traffic_file):
        try:
            simulation_data['goose_pb_traffic_df'] = io.process_traffic_file(goose_pb_traffic_file)
            print("Successfully loaded PB GOOSE traffic data.")
        except Exception as e:
            print(f"An error occurred while loading PB GOOSE traffic: {e}")
    else:
        print("Skipping PB GOOSE traffic file.")

    # Load GOOSE SB traffic data
    goose_sb_traffic_file = get_file_path('goose_sb_traffic', "Select the Excel file for SB GOOSE traffic")
    if goose_sb_traffic_file and os.path.exists(goose_sb_traffic_file):
        try:
            simulation_data['goose_sb_traffic_df'] = io.process_traffic_file(goose_sb_traffic_file)
            print("Successfully loaded SB GOOSE traffic data.")
        except Exception as e:
            print(f"An error occurred while loading SB GOOSE traffic: {e}")
    else:
        print("Skipping SB GOOSE traffic file.")

    # Load GOOSE fault data
    goose_fault_file = get_file_path('goose_faults', "Select the Excel file for GOOSE faults")
    if goose_fault_file and os.path.exists(goose_fault_file):
        try:
            simulation_data['goose_faults_df'] = io.load_goose_faults(goose_fault_file)
            print("Successfully loaded GOOSE fault data.")
        except Exception as e:
            print(f"An error occurred while loading GOOSE faults: {e}")
    else:
        print("Skipping GOOSE fault file.")

    # Load GOOSE response data
    goose_response_file = get_file_path('goose_responses', "Select the Excel file for GOOSE responses")
    if goose_response_file and os.path.exists(goose_response_file):
        try:
            simulation_data['goose_responses_df'] = io.load_goose_responses(goose_response_file)
            print("Successfully loaded GOOSE response data.")
        except Exception as e:
            print(f"An error occurred while loading GOOSE responses: {e}")
    else:
        print("Skipping GOOSE response file.")

    print("--- Data Loading Process Finished ---\n")
    return simulation_data