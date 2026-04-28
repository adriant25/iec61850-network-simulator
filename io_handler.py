# io_handler.py

import pandas as pd
from PyQt5.QtWidgets import QApplication, QFileDialog
import sys
import copy

def get_validated_input(prompt, validation_func, error_message, type_converter=float):
    """
    Continuously prompts the user for input until it's valid.
    Handles commas as decimal separators and type conversion errors.
    """
    while True:
        try:
            user_input = input(prompt).strip().replace(',', '.')
            if not user_input: # Handle empty input
                print("Input cannot be empty.")
                continue
            value = type_converter(user_input)
            if validation_func(value):
                return value
            else:
                print(f"Invalid input. {error_message}")
        except ValueError:
            print("Invalid format. Please enter a valid number.")


def select_excel_file(title):
    """Opens a file dialog to select an Excel file with a custom title."""
    app = QApplication(sys.argv)
    file_path, _ = QFileDialog.getOpenFileName(
        None, title, "", "Excel Files (*.xlsx *.xls)")
    return file_path


def process_switch_excel(file_path):
    """
    Reads the switch Excel file, processes the data from each sheet,
    and identifies TRUNK LINK ports.
    """
    xls = pd.ExcelFile(file_path)
    switch_count = len(xls.sheet_names)  # Count the number of switches (sheets)
    # Dictionary to store data per switch
    data_per_switch = {}
    trunk_links = []  # List to store TRUNK LINK ports
    
    for sheet_name in xls.sheet_names:
        df = pd.read_excel(xls, sheet_name=sheet_name)
        data_per_switch[sheet_name] = df
        # Check if the sheet contains "TRUNK LINK" anywhere in the equipment type
        trunk_row = df[df["TYPE"].str.contains("TRUNK LINK", case=False, na=False)]
        if not trunk_row.empty:
            trunk_port = trunk_row["PORT"].values[0]
            trunk_links.append(trunk_port)
    
    # Validate that if there is more than one switch, there must be at least two TRUNK LINKs
    if switch_count > 1 and len(trunk_links) < 2:
        raise ValueError("Error: All sheets must contain an equipment named 'TRUNK LINK'.")
    
    return switch_count, data_per_switch, trunk_links


def convert_to_int_list(value):
    """
    Converts a string value containing numbers separated by commas or dots
    into a list of integers.
    """
    if pd.notna(value) and isinstance(value, str) and value.strip() != "":
        value_str = str(value)  # Convert to string for safety
        
        if "," in value_str:  # If it contains commas, split by commas
            return [int(i) for i in value_str.split(",")]
        elif "." in value_str:  # If it contains dots, split by dots
            return [int(i) for i in value_str.split(".")]
        elif ";" in value_str:  # If it contains semicolons, split by semicolons
            return [int(i) for i in value_str.split(";")]
        else:  # If it contains neither commas nor dots, return as a list with a single element
            return [int(value_str)]
    else:
        return []


def load_vlans(file_path, switch_count):
    """
    Loads the VLANs Excel file and validates that the number of sheets
    matches the number of switches.
    """
    xls = pd.ExcelFile(file_path)
    # Validate if the number of sheets matches the number of switches
    if len(xls.sheet_names) != switch_count:
        raise ValueError(f"Error: The file must have {switch_count} VLAN sheet(s), but it has {len(xls.sheet_names)}.")
    # Dictionary to store the VLANs for each switch
    vlans_per_switch = {}

    for sheet_name in xls.sheet_names:
        # Read each sheet (representing a switch) into a DataFrame.
        df = pd.read_excel(xls, sheet_name=sheet_name)
        vlans_per_switch[sheet_name] = df
    
    return vlans_per_switch


def load_goose_faults(file_path):
    """Loads the GOOSE faults Excel file and returns a DataFrame with the data."""
    df = pd.read_excel(file_path, dtype={"EQUIPMENT": str, "FLOW ID": int, "BUS": str,"TIME (seconds)": float})
    
    return df


def load_goose_responses(file_path):	
    """
    Loads the GOOSE responses Excel file, converts relevant columns to lists of integers,
    and returns a DataFrame.
    """
    df = pd.read_excel(file_path, dtype={"EQUIPMENT": str, "TRIGGERING FLOW ID": int, "SOURCE": str, "ACTIVATED FLOW IDS IN SB": str, "ACTIVATED FLOW IDS IN PB": str, "ADDITIONAL DELAY (ms)": float})
    # Convert the "ACTIVATED FLOW IDS" columns into lists of integers
    df["ACTIVATED FLOW IDS IN SB"] = df["ACTIVATED FLOW IDS IN SB"].apply(convert_to_int_list)
    df["ACTIVATED FLOW IDS IN PB"] = df["ACTIVATED FLOW IDS IN PB"].apply(convert_to_int_list)

    return df


def process_traffic_file(file_path):
    """
    Processes a traffic data Excel file, converting the 'DESTINO(S)' column
    into lists of strings.
    """
    df = pd.read_excel(file_path)
    # Convert 'DESTINATION(S)' into lists separated by semicolons
    df["DESTINATION(S)"] = df["DESTINATION(S)"].apply(lambda x: x.split(";") if isinstance(x, str) else [])
    
    return df


def initialize_dict_by_equipment(dataset, default_value):
    """
    Initializes a dictionary where each key is an equipment name from the dataset,
    and the value is a copy of the default value.
    """
    equipment_dict = {}
    for df in dataset.values():
        for equipment in df["EQUIPMENT"].tolist():
            # Add the equipment to the dictionary only if it's not already present.
            if equipment not in equipment_dict:
                # Use a copy to prevent multiple entries from sharing the same mutable object (like a list).
                equipment_dict[equipment] = copy.copy(default_value)
    return equipment_dict

def initialize_dict_by_equipment_and_priority(dataset, default_value):
    """
    Creates a dictionary where each key is an equipment name. The value for each
    equipment is another dictionary with priority keys (1 to 7), each initialized
    with a copy of the default value.

    Args:
        dataset (dict): A dictionary of pandas DataFrames.
        default_value: The value to initialize each priority list with (e.g., [], 0, None).

    Returns:
        dict: A dictionary with the structure {equipment: {priority: default_value}}.
    """
    final_dict = {}
    for df in dataset.values():
        if "EQUIPMENT" in df.columns:
            # Use .unique() to get each equipment name only once for efficiency.
            for equipment in df["EQUIPMENT"].unique():
                if equipment not in final_dict:
                    # For each new equipment, create a priority dictionary.
                    # Use a dictionary comprehension for priorities 1 to 7.
                    # It is crucial to use copy.copy() so that each priority has its own independent list.
                    final_dict[equipment] = {p: copy.copy(default_value) for p in range(1, 8)}
    return final_dict


def prepare_bus_data(switch_data):
    """
    Processes switch data for a single bus (PB or SB) to extract key information
    for the simulation, such as link speeds and equipment details.

    Args:
        switch_data (dict): A dictionary containing DataFrames of switch configurations.

    Returns:
        tuple: A tuple containing:
            - highest_link_speed (float): The maximum link speed found in the bus.
            - switch_queue_log (dict): A dictionary to log queue status for each switch.
            - switch_processing_log (dict): A dictionary to log processing time for each switch.
            - switch_names (list): A list of switch names.
            - equipment_info (dict): A dictionary mapping equipment names to their port, link speed, and switch ID.
    """
    if not switch_data:
        return 0, {}, {}, [], {}

    link_speeds = [df['LINK (Mbps)'].max() for df in switch_data.values()]
    highest_link_speed = max(link_speeds) if link_speeds else 0

    switch_queue_log = {name: [[0]*9] for name in switch_data.keys()}
    switch_processing_log = {name: [[0,0]] for name in switch_data.keys()}
    switch_names = list(switch_data.keys())
    
    equipment_info = {}
    for sw_id, (switch_name, df) in enumerate(switch_data.items()):
        for _, row in df.iterrows():
            equipment = row["EQUIPMENT"]
            port = row.get("PORT")
            link_speed = row.get("LINK (Mbps)")
            equipment_info[equipment] = (port, link_speed, sw_id)
            
    return highest_link_speed, switch_queue_log, switch_processing_log, switch_names, equipment_info


def create_response_action_dict(response_df, bus_origin):
    """
    Creates a nested dictionary for quick lookups of GOOSE response actions.
    Structure: {equipment: {triggering_flow_id: (delay, {pb_flows}, {sb_flows})}}
    """
    action_dict = {}
    if response_df is None:
        return action_dict
        
    filtered_df = response_df[response_df["SOURCE"] == bus_origin]
    for _, row in filtered_df.iterrows():
        equipment = row["EQUIPMENT"]
        trigger_flow_id = row["TRIGGERING FLOW ID"]
        
        if equipment not in action_dict:
            action_dict[equipment] = {}
            
        action_dict[equipment][trigger_flow_id] = (
            float(row["ADDITIONAL DELAY (ms)"]) / 1000,
            set(row["ACTIVATED FLOW IDS IN PB"]) if isinstance(row["ACTIVATED FLOW IDS IN PB"], list) else set(),
            set(row["ACTIVATED FLOW IDS IN SB"]) if isinstance(row["ACTIVATED FLOW IDS IN SB"], list) else set(),
        )
    return action_dict