# reporting.py

import analysis
import matplotlib.pyplot as plt
import os
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
from plotly.subplots import make_subplots
from collections import defaultdict
import numpy as np

def process_and_plot_delays(arrived_packets, bus_suffix=""):
    """
    Processes and plots packet delays (SV, GOOSE, PTP) for each equipment.
    
    Args:
        arrived_packets (dict): Dictionary with equipment -> list of packets.
        bus_suffix (str): Suffix to differentiate the data source (e.g., "" or "_SB").
    """
    for equipment, packet_list in arrived_packets.items():
        if not packet_list:
            continue

        sv_dict, goose_dict, ptp_dict = {}, {}, {}

        # --- Classify packets ---
        for item in packet_list:
            flow_id = item[5]
            packet_type = item[4]

            if packet_type == "SV":
                sv_dict.setdefault(flow_id, []).append(item)
            elif packet_type == "GOOSE":
                goose_dict.setdefault(flow_id, []).append(item)
            elif "PTP" in packet_type:
                ptp_dict.setdefault(packet_type, []).append(item)

        # --- Process each type ---
        if sv_dict:
            plot_delay_breakdown(sv_dict, equipment, "SV", bus_suffix, base_idx=8)

        if goose_dict:
            plot_delay_breakdown(goose_dict, equipment, "GOOSE", bus_suffix, base_idx=9)

        if ptp_dict:
            plot_delay_breakdown(ptp_dict, equipment, "PTP", bus_suffix, base_idx=7)


def plot_delay_breakdown(classified_dict, equipment, packet_type, bus_suffix, base_idx):
    """
    Plots a stacked bar chart of delay contributions for each segment of a packet's journey.
    """
    colors = plt.cm.tab10.colors

    for flow_id, packets in classified_dict.items():
        all_differences = []
        all_labels = []

        for item in packets:
            base = item[base_idx]
            values = item[base_idx:]
            names = item[6]

            # Calculate partial differences (delay per segment)
            differences = [values[i] - values[i - 1] for i in range(1, len(values))]
            differences.append(values[-1] - base)  # Final (total) difference

            all_differences.append(differences)

            # Segment labels
            segment_labels = [f"{names[i]} -> {names[i+1]}" for i in range(len(names) - 1)]
            all_labels = segment_labels  # same set for all packets in the flow

        # Prepare data for visualization (excluding the total delay)
        visual_differences = [d[:-1] for d in all_differences]
        differences_per_segment = list(zip(*visual_differences))

        # --- Plotting ---
        fig, ax = plt.subplots(figsize=(10, 6))
        bottom = [0] * len(packets)

        for i, segment_delays in enumerate(differences_per_segment):
            ax.bar(range(len(packets)), segment_delays, bottom=bottom,
                   color=colors[i % len(colors)], label=all_labels[i])
            bottom = [bottom[j] + segment_delays[j] for j in range(len(packets))]

        title = f"{equipment} - Delay per Packet for {packet_type}"
        if bus_suffix:
            title += f" ({bus_suffix})"
        title += f" - Flow {flow_id}"

        ax.set_title(title)
        ax.set_xlabel("Packet")
        ax.set_ylabel("Delay (ms)")
        ax.set_xticks(range(len(packets)))
        ax.set_xticklabels([f"Pkt {i+1}" for i in range(len(packets))], rotation=45)
        ax.legend(title="Path Segment", bbox_to_anchor=(1.05, 1), loc='upper left')
        plt.tight_layout()
        plt.show()

def _plot_instantaneous_throughput(fig, row, col, log_data, sim_time, link_capacity_mbps):
    """
    Adds two throughput traces (instantaneous and cumulative) to a Plotly subplot
    and returns the data as DataFrames.

    Args:
        fig (go.Figure): The Plotly figure object to add traces to.
        row (int): The subplot row.
        col (int): The subplot column.
        log_data (list): Log with entries [size_bytes, priority, start_time, end_time].
        title (str): Title of the subplot.
        sim_time (float): Total simulation time (s).
        link_capacity_mbps (float): The maximum capacity of the link in Mbps.

    Returns:
        tuple: A tuple containing two pandas DataFrames (instantaneous_df, cumulative_df).
    """    # If there's no valid data, add a flat line at zero.

    if not log_data or len(log_data) <= 1:
        fig.add_trace(go.Scatter(x=[0, sim_time], y=[0, 0], mode='lines', name='No Data'), row=row, col=col)
        no_data_df = pd.DataFrame({'Status': ['No data available for this metric (link not used).']})
        return no_data_df

    log_array = np.array(log_data[1:])  # Remove placeholder
    sizes = log_array[:, 0] * 8  # bits
    ends = log_array[:, 3] # Use packet end times for accurate throughput calculation

    
    # --- Plotting Optimization: Downsampling for large datasets ---
    MAX_PLOT_POINTS = 5000 # A reasonable limit for interactive plots
    
    # 1. Instantaneous Throughput (1ms window)
    window_size_ms = 1.0 # Fixed window size for instantaneous throughput
    window_size_s = window_size_ms / 1000.0
    num_bins = int(np.ceil(sim_time / window_size_s))

    if num_bins > MAX_PLOT_POINTS:
        # Adjust window size to not exceed max points, reducing plot resolution
        window_size_s = sim_time / MAX_PLOT_POINTS
        num_bins = MAX_PLOT_POINTS

    bins = np.linspace(0, sim_time, num_bins + 1)
    
    bits_per_bin, _ = np.histogram(ends, bins=bins, weights=sizes)
    throughput_per_bin = bits_per_bin / window_size_s / 1e6  # Mbps

    # Cap the instantaneous throughput at the link's maximum capacity.
    if link_capacity_mbps is not None:
        throughput_per_bin = np.minimum(throughput_per_bin, link_capacity_mbps)

    # Create a DataFrame to hold all instantaneous throughput data
    instantaneous_df = pd.DataFrame({'Time_s': bins[:-1]})
    instantaneous_df['Total_Throughput_Mbps'] = throughput_per_bin

    # --- Plot stacked area for throughput by priority ---
    for priority in range(1, 8):
        # Filter packets for the current priority
        prio_mask = log_array[:, 1] == priority
        if not np.any(prio_mask):
            instantaneous_df[f'P{priority}_Mbps'] = 0
            continue

        prio_sizes = log_array[prio_mask, 0] * 8  # bits
        prio_ends = log_array[prio_mask, 3]

        prio_bits_per_bin, _ = np.histogram(prio_ends, bins=bins, weights=prio_sizes)
        prio_throughput_per_bin = prio_bits_per_bin / window_size_s / 1e6  # Mbps
        instantaneous_df[f'P{priority}_Mbps'] = prio_throughput_per_bin

        fig.add_trace(go.Scatter(
            x=bins, y=prio_throughput_per_bin, mode='lines',
            line=dict(shape='hv', width=0.5), stackgroup='one', name=f'Priority {priority}'
        ), row=row, col=col) # Add to the specified subplot

    fig.add_trace(
        go.Scatter(
            x=bins, 
            y=throughput_per_bin,
            mode='lines', 
            name='Instantaneous (1ms)',
            line=dict(shape='hv', color='black', dash='dash'),
            visible='legendonly', # Initially hidden, can be toggled
            hovertemplate='Time: %{x:.4f} s<br>Throughput: %{y:.2f} Mbps'
        ),
        row=row, col=col
    )

    # Update subplot titles
    fig.update_yaxes(title_text="Throughput (Mbps)", row=row, col=col)
    fig.update_xaxes(title_text="Time (s)", row=row, col=col)

    return instantaneous_df

def _plot_cumulative_throughput(fig, row, col, log_data, sim_time):
    """
    Helper to calculate and plot the cumulative throughput, broken down by priority and total.
    """
    if not log_data or len(log_data) <= 1:
        fig.add_trace(go.Scatter(x=[0, sim_time], y=[0, 0], mode='lines', name='No Data'), row=row, col=col)
        no_data_df = pd.DataFrame({'Status': ['No data available for this metric.']})
        return no_data_df

    log_array = np.array(log_data[1:]) # Remove placeholder

    # Sort all packets by start time to get a common time base for cumulative calculations
    all_starts = log_array[:, 2]
    unique_sorted_starts = np.sort(np.unique(all_starts))

    
    # --- Plotting Optimization: Downsampling for large datasets ---
    MAX_PLOT_POINTS = 5000
    if len(unique_sorted_starts) > MAX_PLOT_POINTS:
        # If too many points, create a linearly spaced time axis for plotting
        plot_times = np.linspace(unique_sorted_starts[0], unique_sorted_starts[-1], MAX_PLOT_POINTS)
    else:
        plot_times = unique_sorted_starts
        
    # Initialize DataFrame for cumulative throughput, using the potentially downsampled time axis
    cumulative_df = pd.DataFrame({'Time_s': plot_times})
    
    # --- Calculate and Plot Total Cumulative Throughput ---
    total_sizes = log_array[:, 0] * 8  # bits
    
    # Create a temporary DataFrame for total cumulative calculation with ALL data points
    temp_total_df = pd.DataFrame({'Time_s': all_starts, 'Size_bits': total_sizes})
    temp_total_df = temp_total_df.sort_values(by='Time_s').reset_index(drop=True)
    temp_total_df['Cumulative_Bits'] = temp_total_df['Size_bits'].cumsum()
    
    # Merge with the main cumulative_df to align timestamps. 'backward' finds the last known value.
    cumulative_df = pd.merge_asof(cumulative_df, temp_total_df[['Time_s', 'Cumulative_Bits']], on='Time_s', direction='backward')
    
    # Calculate cumulative throughput, handling division by zero
    non_zero_time = np.where(cumulative_df['Time_s'] == 0, 1e-9, cumulative_df['Time_s'])
    cumulative_df['Total_Cumulative_Mbps'] = cumulative_df['Cumulative_Bits'] / non_zero_time / 1e6
    cumulative_df.drop(columns=['Cumulative_Bits'], inplace=True) # Clean up temp column
    cumulative_df['Total_Cumulative_Mbps'] = cumulative_df['Total_Cumulative_Mbps'].fillna(method='ffill').fillna(0)

    fig.add_trace(go.Scatter(
        x=cumulative_df['Time_s'], y=cumulative_df['Total_Cumulative_Mbps'], mode='lines',
        name='Total Cumulative', line=dict(color='black', dash='dash'),
        hovertemplate='Time: %{x:.4f} s<br>Total Cumulative: %{y:.2f} Mbps',
        legendgroup=f'{row}{col}', showlegend=True
    ), row=row, col=col)

    # --- Calculate and Plot Cumulative Throughput for each Priority ---
    for priority in range(1, 8):
        prio_mask = log_array[:, 1] == priority
        if not np.any(prio_mask):
            cumulative_df[f'P{priority}_Cumulative_Mbps'] = 0 # Add column with zeros if no data
            continue

        prio_starts = log_array[prio_mask, 2]
        prio_sizes = log_array[prio_mask, 0] * 8  # bits

        temp_prio_df = pd.DataFrame({'Time_s': prio_starts, 'Size_bits': prio_sizes})
        temp_prio_df = temp_prio_df.sort_values(by='Time_s').reset_index(drop=True)
        temp_prio_df['Cumulative_Bits'] = temp_prio_df['Size_bits'].cumsum()
        temp_prio_df.rename(columns={'Cumulative_Bits': f'Cumulative_Bits_{priority}'}, inplace=True)

        # Merge with the main cumulative_df to align timestamps
        # Select only the necessary columns to avoid merge conflicts on 'Size_bits'
        columns_to_merge = ['Time_s', f'Cumulative_Bits_{priority}']
        cumulative_df = pd.merge_asof(cumulative_df, temp_prio_df[columns_to_merge], 
                                      on='Time_s', direction='backward')
        
        # Calculate cumulative throughput for this priority
        non_zero_time_prio = np.where(cumulative_df['Time_s'] == 0, 1e-9, cumulative_df['Time_s'])
        cumulative_df[f'P{priority}_Cumulative_Mbps'] = cumulative_df[f'Cumulative_Bits_{priority}'] / non_zero_time_prio / 1e6
        cumulative_df.drop(columns=[f'Cumulative_Bits_{priority}'], inplace=True) # Clean up temp column
        cumulative_df[f'P{priority}_Cumulative_Mbps'] = cumulative_df[f'P{priority}_Cumulative_Mbps'].fillna(method='ffill').fillna(0)

        fig.add_trace(go.Scatter(
            x=cumulative_df['Time_s'], y=cumulative_df[f'P{priority}_Cumulative_Mbps'], mode='lines',
            name=f'Priority {priority} Cumulative',
            hovertemplate=f'Time: %{{x:.4f}} s<br>P{priority} Cumulative: %{{y:.2f}} Mbps',
            legendgroup=f'{row}{col}'
        ), row=row, col=col)

    fig.update_yaxes(title_text="Cumulative Throughput (Mbps)", row=row, col=col)
    fig.update_xaxes(title_text="Time (s)", row=row, col=col)

    return cumulative_df


def plot_throughput_subplots(link_name, in_log, out_log, sim_time, link_capacity_mbps):
    """
    Generates a single interactive Plotly figure with two subplots for input and output throughput.
    
    Args:
        link_name (str): The name of the link/equipment being plotted.
        in_log (list): Log data for input packets.
        out_log (list): Log data for output packets.
        sim_time (float): Total simulation time.
        link_capacity_mbps (float): The capacity of the link in Mbps.
    """
    fig = make_subplots(
        rows=4, cols=1,
        shared_xaxes=True, 
        subplot_titles=(
            'Input Instantaneous Throughput (Equipment -> Switch)',
            'Input Cumulative Throughput (Equipment -> Switch)',
            'Output Instantaneous Throughput (Switch -> Equipment)',
            'Output Cumulative Throughput (Switch -> Equipment)'
        ),
        vertical_spacing=0.08
    )

    # --- Subplot 1: Input Instantaneous Throughput ---
    in_inst_df = _plot_instantaneous_throughput(fig, 1, 1, in_log, sim_time, link_capacity_mbps)
    # --- Subplot 2: Input Cumulative Throughput ---
    in_cum_df = _plot_cumulative_throughput(fig, 2, 1, in_log, sim_time)
    # --- Subplot 3: Output Instantaneous Throughput ---
    out_inst_df = _plot_instantaneous_throughput(fig, 3, 1, out_log, sim_time, link_capacity_mbps)
    # --- Subplot 4: Output Cumulative Throughput ---
    out_cum_df = _plot_cumulative_throughput(fig, 4, 1, out_log, sim_time)

    fig.update_layout(
        title_text=f'Throughput Analysis for Link: {link_name}',
        height=1200 # Increased height for better visibility of 4 plots
    )
    
    # --- Save plot and data to files ---
    # Create the directory structure: Results/Detailed_Plots/<link_name>/throughput/
    base_dir = os.path.join("Results", "Detailed_Plots")
    plot_dir = os.path.join(base_dir, link_name, "throughput")
    os.makedirs(plot_dir, exist_ok=True)

    # Save the interactive plot as an HTML file
    html_filename = os.path.join(plot_dir, f"throughput_graph_{link_name}.html")
    fig.write_html(html_filename)    

    # Save the data to an Excel file
    excel_filename = os.path.join(plot_dir, f"throughput_data_{link_name}.xlsx")
    try:
        with pd.ExcelWriter(excel_filename, engine='xlsxwriter') as writer:
            # Rename the main throughput column for clarity in Excel
            in_inst_df.rename(columns={'Total_Throughput_Mbps': 'Throughput_Mbps'}).to_excel(writer, sheet_name='Input_Instantaneous', index=False)
            in_cum_df.to_excel(writer, sheet_name='Input_Cumulative', index=False)

            out_inst_df.rename(columns={'Total_Throughput_Mbps': 'Throughput_Mbps'}).to_excel(writer, sheet_name='Output_Instantaneous', index=False)
            out_cum_df.to_excel(writer, sheet_name='Output_Cumulative', index=False)
        print(f"\nSuccessfully saved throughput analysis for '{link_name}'.")
        print(f" -> Graph (HTML) and data (Excel) have been saved in: {plot_dir}")
    except PermissionError:
        print(f"\n[ERROR] Could not write to the data file: {excel_filename}")
        print("        Please make sure the file is not open in another program.")
        print(f"        Skipping data file generation for '{link_name}'.")

    # Show the plot in the default web browser
    fig.show(renderer="browser")

def _plot_instantaneous_queue(fig, row, col, df, sim_time):
    """
    Helper to plot instantaneous total queue size and stacked priorities.
    Optimized to downsample if there are too many data points.
    """
    # Ensure the 'Time' column is numeric (float seconds) before any processing.
    if pd.api.types.is_timedelta64_dtype(df['Time']):
        df['Time'] = df['Time'].dt.total_seconds()

    # --- Plotting Optimization: Downsampling for large datasets ---
    MAX_PLOT_POINTS = 5000
    if len(df) > MAX_PLOT_POINTS:
        # Resample by taking the mean over larger time intervals
        # First, convert the 'Time' column (in seconds) to a TimedeltaIndex
        df_temp = df.copy()
        df_temp['Time'] = pd.to_timedelta(df_temp['Time'], unit='s')
        resample_rule = f"{sim_time / MAX_PLOT_POINTS * 1000:.4f}ms"
        df_plot = df_temp.set_index('Time').resample(resample_rule).mean().reset_index()
        # Convert Timedelta back to float seconds for plotting and calculations
        # This ensures that all subsequent operations use numeric time.
        df_plot['Time'] = df_plot['Time'].dt.total_seconds()
    else:
        df_plot = df

    # Plot instantaneous total queue depth
    fig.add_trace(go.Scatter(
        x=df_plot['Time'], y=df_plot['Total'], mode='lines',
        line=dict(shape='hv', color='black'), name='Total Queue Size',
        hovertemplate='Time: %{x:.4f} s<br>Total Size: %{y} Bytes',
        legendgroup=f'{row}{col}', showlegend=True
    ), row=row, col=col)

    # Plot stacked area for queue depth by priority
    for i in range(7):
        priority_col = f'P{i+1}'
        if df_plot[priority_col].sum() > 0:
            fig.add_trace(go.Scatter(
                x=df_plot['Time'], y=df_plot[priority_col], mode='lines',
                line=dict(shape='hv', width=0.5), stackgroup='one',
                name=f'Priority {i+1}',
                hovertemplate=f'Time: %{{x:.4f}} s<br>P{i+1} Size: %{{y}} Bytes',
                legendgroup=f'{row}{col}'
            ), row=row, col=col)
    
    fig.update_yaxes(title_text="Queue Depth (Bytes)", row=row, col=col)
    fig.update_xaxes(title_text="Time (s)", range=[0, sim_time], row=row, col=col)

def _plot_cumulative_queue(fig, row, col, df, sim_time):
    """
    Helper to calculate and plot the cumulative average queue size, broken down by priority and total.
    """
    # Ensure the 'Time' column is numeric (float seconds) before any processing.
    if pd.api.types.is_timedelta64_dtype(df['Time']):
        df['Time'] = df['Time'].dt.total_seconds()

    # --- Plotting Optimization: Downsampling for large datasets ---
    MAX_PLOT_POINTS = 5000
    if len(df) > MAX_PLOT_POINTS:
        # Resample by taking the mean over larger time intervals
        df_temp = df.copy()
        df_temp['Time'] = pd.to_timedelta(df_temp['Time'], unit='s')
        resample_rule = f"{sim_time / MAX_PLOT_POINTS * 1000:.4f}ms"
        df_plot = df_temp.set_index('Time').resample(resample_rule).mean().reset_index()
        # Convert Timedelta back to float seconds for plotting and calculations
        # This ensures that all subsequent operations use numeric time.
        df_plot['Time'] = df_plot['Time'].dt.total_seconds()
    else:
        df_plot = df

    # Common calculations on the downsampled dataframe
    time_diffs = df_plot['Time'].diff().fillna(0)
    non_zero_time = df_plot['Time'].replace(0, 1e-9)
    
    # Note: We return the downsampled data for consistency with the plot
    cumulative_avg_df = pd.DataFrame({'Time': df_plot['Time']})

    # --- Plot Total Cumulative Average ---
    queue_size_in_interval_total = df_plot['Total'].shift(1).fillna(0)
    cumulative_byte_seconds_total = (queue_size_in_interval_total * time_diffs).cumsum()
    cumulative_avg_queue_total = cumulative_byte_seconds_total / non_zero_time
    cumulative_avg_df['Total_Avg_Bytes'] = cumulative_avg_queue_total

    fig.add_trace(go.Scatter(
        x=df_plot['Time'], y=cumulative_avg_queue_total, mode='lines',
        name='Total Cumulative Avg.', line=dict(color='black', dash='dash'),
        hovertemplate='Time: %{x:.4f} s<br>Total Avg Size: %{y:.2f} Bytes',
        legendgroup=f'{row}{col}', showlegend=True
    ), row=row, col=col)

    # --- Plot Cumulative Average for each Priority ---
    for i in range(7):
        priority_col = f'P{i+1}'
        if df_plot[priority_col].sum() > 0:
            queue_size_in_interval_prio = df_plot[priority_col].shift(1).fillna(0)
            cumulative_byte_seconds_prio = (queue_size_in_interval_prio * time_diffs).cumsum()
            cumulative_avg_queue_prio = cumulative_byte_seconds_prio / non_zero_time
            cumulative_avg_df[f'P{i+1}_Avg_Bytes'] = cumulative_avg_queue_prio

            fig.add_trace(go.Scatter(
                x=df_plot['Time'], y=cumulative_avg_queue_prio, mode='lines',
                name=f'P{i+1} Avg.', hovertemplate=f'Time: %{{x:.4f}} s<br>P{i+1} Avg Size: %{{y:.2f}} Bytes',
                legendgroup=f'{row}{col}'
            ), row=row, col=col)

    fig.update_yaxes(title_text="Avg. Queue Depth (Bytes)", row=row, col=col)
    fig.update_xaxes(title_text="Time (s)", range=[0, sim_time], row=row, col=col)
    
    return cumulative_avg_df

def plot_queue_depth_subplots(link_name, in_log, out_log, sim_time):
    """
    Generates an interactive Plotly figure with a 4x1 grid for queue depth analysis.
    - Row 1: Input Instantaneous
    - Row 2: Input Cumulative
    - Row 3: Output Instantaneous
    - Row 4: Output Cumulative
    """
    fig = make_subplots(
        rows=4, cols=1,
        shared_xaxes=True,
        subplot_titles=(
            'Input Instantaneous Depth', 'Input Cumulative Avg. Depth',
            'Output Instantaneous Depth', 'Output Cumulative Avg. Depth'
        ),
        vertical_spacing=0.08
    )

    # --- Process and Plot Data ---
    logs = {'in': in_log, 'out': out_log}
    dfs = {}
    
    for key, log_data in logs.items():
        if log_data and len(log_data) > 2:
            df = pd.DataFrame(log_data, columns=[f'P{i+1}' for i in range(7)] + ['Total', 'Time']).iloc[1:]
            dfs[key] = df
        else:
            dfs[key] = None

    # Plot Input Data (Row 1)
    if dfs['in'] is not None:
        _plot_instantaneous_queue(fig, 1, 1, dfs['in'], sim_time)
        in_cum_avg = _plot_cumulative_queue(fig, 2, 1, dfs['in'], sim_time)
    else:
        fig.add_annotation(text="No Data", xref="paper", yref="paper", x=0.5, y=0.88, showarrow=False)
        fig.add_annotation(text="No Data", xref="paper", yref="paper", x=0.5, y=0.63, showarrow=False)

    # Plot Output Data (Row 2)
    if dfs['out'] is not None:
        _plot_instantaneous_queue(fig, 3, 1, dfs['out'], sim_time)
        out_cum_avg = _plot_cumulative_queue(fig, 4, 1, dfs['out'], sim_time)
    else:
        fig.add_annotation(text="No Data", xref="paper", yref="paper", x=0.5, y=0.38, showarrow=False)
        fig.add_annotation(text="No Data", xref="paper", yref="paper", x=0.5, y=0.13, showarrow=False)

    fig.update_layout(
        title_text=f'Queue Depth Analysis for Link: {link_name}',
        height=1200, # Increased height for better visibility of 4 plots
        hovermode='x unified'
    )

    # --- Prepare DataFrames for Excel Export ---
    def prepare_dfs_for_excel(df, cumulative_avg_series):
        """Prepares the dataframes for a given log (input or output)."""
        if df is None:
            no_data_df = pd.DataFrame({'Status': ['No data available for this metric (port not used).']})
            return no_data_df, no_data_df, no_data_df
        
        instantaneous_df = df[['Time', 'Total']].copy()
        instantaneous_df.rename(columns={'Total': 'Total_Queue_Bytes'}, inplace=True)
        priority_df = df.copy()
        # The cumulative_avg_series is already a complete DataFrame
        cumulative_df = cumulative_avg_series

        return instantaneous_df, priority_df, cumulative_df
    
    # Define Excel's row limit to prevent errors
    EXCEL_ROW_LIMIT = 1048576

    def downsample_for_excel(df):
        """Downsamples a DataFrame if it exceeds Excel's row limit."""
        if df is not None and len(df) > EXCEL_ROW_LIMIT:
            # Calculate the correct step to ensure the number of rows is below the limit.
            # This is equivalent to math.ceil(len(df) / (EXCEL_ROW_LIMIT - 1)).
            step = (len(df) + EXCEL_ROW_LIMIT - 2) // (EXCEL_ROW_LIMIT - 1)
            print(f"    (Downsampling DataFrame for Excel from {len(df)} to approx. {len(df)//step} rows)")
            return df.iloc[::step]
        return df

    in_inst_df, in_prio_df, in_cum_df = prepare_dfs_for_excel(dfs.get('in'), locals().get('in_cum_avg'))
    out_inst_df, out_prio_df, out_cum_df = prepare_dfs_for_excel(dfs.get('out'), locals().get('out_cum_avg'))

    # --- Save plot and data to files ---
    base_dir = os.path.join("Results", "Detailed_Plots")
    plot_dir = os.path.join(base_dir, link_name, "queue_depth")
    os.makedirs(plot_dir, exist_ok=True)

    # Save HTML
    html_filename = os.path.join(plot_dir, f"queue_depth_graph_{link_name}.html")
    fig.write_html(html_filename)

    # Save Excel
    excel_filename = os.path.join(plot_dir, f"queue_depth_data_{link_name}.xlsx")
    try:
        with pd.ExcelWriter(excel_filename, engine='xlsxwriter') as writer:
            downsample_for_excel(in_inst_df).to_excel(writer, sheet_name='Input_Instantaneous', index=False)
            downsample_for_excel(in_prio_df).to_excel(writer, sheet_name='Input_By_Priority', index=False)
            downsample_for_excel(in_cum_df).to_excel(writer, sheet_name='Input_Cumulative_Avg', index=False)
            downsample_for_excel(out_inst_df).to_excel(writer, sheet_name='Output_Instantaneous', index=False)
            downsample_for_excel(out_prio_df).to_excel(writer, sheet_name='Output_By_Priority', index=False)
            downsample_for_excel(out_cum_df).to_excel(writer, sheet_name='Output_Cumulative_Avg', index=False)
        print(f"\nSuccessfully saved queue depth analysis for '{link_name}'.")
        print(f" -> Graph (HTML) and data (Excel) have been saved in: {plot_dir}")
    except PermissionError:
        print(f"\n[ERROR] Could not write to the data file: {excel_filename}")
        print("        Please make sure the file is not open in another program.")
        print(f"        Skipping data file generation for '{link_name}'.")

    # Show plot
    fig.show(renderer="browser")

def plot_delay_per_flow(flow_id_str, packets):
    """
    Generates a stacked bar chart in Plotly for the delay of a single flow.
    Optimized to downsample data for plotting if the number of packets is large.
    """
    if not packets:
        print(f"No packets found for flow {flow_id_str}. Skipping plot.")
        return

    # ID format: Bus|Source_Suffix|TrafficType|FlowID|Destination
    _, source, traffic_type, flow_id, dest = flow_id_str.split('|')
    
    # --- Plotting Optimization: Downsample if too many packets ---
    MAX_PLOT_POINTS = 5000
    if len(packets) > MAX_PLOT_POINTS:
        print(f"    (Flow has {len(packets)} packets, downsampling to {MAX_PLOT_POINTS} for plotting)")
        # Select a subset of packets for plotting
        indices = np.linspace(0, len(packets) - 1, MAX_PLOT_POINTS, dtype=int)
        packets_for_plot = [packets[i] for i in indices]
    else:
        packets_for_plot = packets

    # --- Data Preparation for PLOTTING (using downsampled data) ---
    plot_delays_per_segment = defaultdict(list)
    plot_segment_names = []
    plot_packet_indices = []
    plot_arrival_times = []
    plot_total_delays_ms = []

    for i, packet in enumerate(packets_for_plot):
        plot_packet_indices.append(f"Pkt {i}")
        route_names = packet[6]

        if traffic_type == "SV": timestamp_start_index = 8
        elif traffic_type == "GOOSE": timestamp_start_index = 9
        else: timestamp_start_index = 7
        timestamps = packet[timestamp_start_index:]

        creation_time = packet[timestamp_start_index]
        arrival_time = packet[-1]
        plot_arrival_times.append(arrival_time)
        plot_total_delays_ms.append((arrival_time - creation_time) * 1000)

        for j in range(1, len(timestamps)):
            segment_delay = (timestamps[j] - timestamps[j-1]) * 1000
            segment_name = f"{route_names[j-1]} -> {route_names[j]}" if j < len(route_names) else f"Segment {j}"
            plot_delays_per_segment[segment_name].append(segment_delay)
            if segment_name not in plot_segment_names:
                plot_segment_names.append(segment_name)

    # --- Create Figure and Subplots ---
    fig = make_subplots(
        rows=2, cols=1,
        shared_xaxes=False,
        subplot_titles=("Delay Breakdown per Packet", "End-to-End Delay vs. Arrival Time"),
        vertical_spacing=0.25
    )
    
    # Subplot 1: Stacked Bar Chart (using plot data)
    for name in plot_segment_names:
        fig.add_trace(go.Bar(
            x=plot_packet_indices, y=plot_delays_per_segment[name], name=name,
            hovertemplate=f'Segment: {name}<br>Packet: %{{x}}<br>Delay: %{{y:.4f}} ms',
        ), row=1, col=1)

    # Subplot 2: Scatter Plot (using plot data)
    fig.add_trace(go.Scatter(
        x=plot_arrival_times, y=plot_total_delays_ms, mode='markers', name='Packet Delay',
        hovertemplate='Arrival Time: %{x:.6f} s<br>Total Delay: %{y:.4f} ms',
        marker=dict(color='royalblue')
    ), row=2, col=1)

    fig.update_layout(
        height=800, barmode='stack',
        title=f"Delay Breakdown for {traffic_type}: {source} -> {dest} (Flow: {flow_id})",
        legend_title="Path Segment", hovermode='x unified'
    )
    fig.update_xaxes(title_text="Packet Number", row=1, col=1)
    fig.update_yaxes(title_text="Total Delay (ms)", row=1, col=1)
    fig.update_xaxes(title_text="Arrival Time (s)", row=2, col=1)
    fig.update_yaxes(title_text="Total Delay (ms)", row=2, col=1)

    # --- Data Preparation for EXCEL (using ALL original packets) ---
    excel_delays_per_segment = defaultdict(list)
    excel_segment_names = []
    excel_packet_indices = []
    excel_arrival_times = []
    excel_total_delays_ms = []

    for i, packet in enumerate(packets): # Use the original 'packets' list
        excel_packet_indices.append(f"Pkt {i}")
        route_names = packet[6]

        if traffic_type == "SV": timestamp_start_index = 8
        elif traffic_type == "GOOSE": timestamp_start_index = 9
        else: timestamp_start_index = 7
        timestamps = packet[timestamp_start_index:]

        creation_time = packet[timestamp_start_index]
        arrival_time = packet[-1]
        excel_arrival_times.append(arrival_time)
        excel_total_delays_ms.append((arrival_time - creation_time) * 1000)

        for j in range(1, len(timestamps)):
            segment_delay = (timestamps[j] - timestamps[j-1]) * 1000
            segment_name = f"{route_names[j-1]} -> {route_names[j]}" if j < len(route_names) else f"Segment {j}"
            excel_delays_per_segment[segment_name].append(segment_delay)
            if segment_name not in excel_segment_names:
                excel_segment_names.append(segment_name)

    # --- Save plot and data to files (with descriptive folder names) ---
    # Create a safe, human-readable name for the folder and files.
    safe_source = source.replace('_PB', '').replace('_SB', '')
    # For PTP, flow_id is the full message name. For others, it's a number.
    safe_flow_id = str(flow_id).replace('PTP ', '').replace(' Message', '').replace(' ', '')
    
    # Clean up traffic type to remove bus suffixes for a cleaner folder name
    safe_traffic_type = traffic_type.replace(' (PB)', '').replace(' (SB)', '')
    folder_name = f"{safe_traffic_type}_{safe_source}_{safe_flow_id}_{dest}"

    base_dir = os.path.join("Results", "Detailed_Plots", "Flow_Plots")
    plot_dir = os.path.join(base_dir, folder_name)
    os.makedirs(plot_dir, exist_ok=True)

    html_filename = os.path.join(plot_dir, f"delay_graph_{folder_name}.html")
    fig.write_html(html_filename)
    
    excel_filename = os.path.join(plot_dir, f"delay_data_{folder_name}.xlsx")
    try:
        with pd.ExcelWriter(excel_filename, engine='xlsxwriter') as writer:
            # --- DataFrame Creation with Padding ---
            # This handles cases where packets have different numbers of segments (e.g., PTP broadcast)
            # by padding shorter lists with NaN.
            
            # 1. Create a DataFrame from the dictionary of lists. This will have unequal lengths.
            df_breakdown_from_dict = pd.DataFrame.from_dict(excel_delays_per_segment, orient='index').transpose()
            
            # 2. Add the packet index and total delay columns.
            df_breakdown_from_dict.insert(0, 'Packet_Index', excel_packet_indices)
            df_breakdown_from_dict['Total_Delay_ms'] = excel_total_delays_ms
            
            # 3. Ensure the segment columns are in a consistent order.
            final_columns = ['Packet_Index'] + excel_segment_names + ['Total_Delay_ms']
            df_breakdown_final = df_breakdown_from_dict.reindex(columns=final_columns)
            df_breakdown_final.to_excel(writer, sheet_name='Delay_Breakdown', index=False)
            pd.DataFrame({'Arrival_Time_s': excel_arrival_times, 'Total_Delay_ms': excel_total_delays_ms}).to_excel(writer, sheet_name='Delay_vs_Time', index=False)
    except PermissionError:
        print(f"[ERROR] Could not write to {excel_filename}. File might be open.")

    print(f"\nSuccessfully saved delay analysis for flow '{flow_id_str}'.")
    print(f" -> Graph (HTML) and data (Excel) have been saved in: {plot_dir}")

    fig.show(renderer="browser")

def plot_jitter_per_flow(flow_id_str, packets):
    """
    Generates a line chart in Plotly for the jitter of a single flow.
    Jitter is calculated as the difference in delay between consecutive packets.
    Optimized to downsample data for plotting if the number of packets is large.
    """
    if len(packets) < 2:
        print(f"Not enough packets (found {len(packets)}) to calculate jitter for flow {flow_id_str}. Skipping plot.")
        return

    # New ID format: Bus|Source_Suffix|TrafficType|FlowID|Destination
    _, source, traffic_type, flow_id, dest = flow_id_str.split('|')

    # Sort packets by arrival time to ensure correct jitter calculation
    packets.sort(key=lambda p: p[-1])

    # --- Calculate Jitter for ALL packets (for Excel) ---
    delays = []
    if traffic_type == "SV": timestamp_start_index = 8
    elif traffic_type == "GOOSE": timestamp_start_index = 9
    else: timestamp_start_index = 7
        
    for packet in packets:
        creation_time = packet[timestamp_start_index]
        arrival_time = packet[-1]
        delays.append(arrival_time - creation_time)

    excel_jitters_ms = [abs(delays[i] - delays[i-1]) * 1000 for i in range(1, len(delays))]
    excel_arrival_times_for_jitter = [p[-1] for p in packets[1:]]
    excel_packet_indices = [f"Pkt {i+1}-{i+2}" for i in range(len(excel_jitters_ms))]

    # --- Plotting Optimization: Downsample if too many points ---
    MAX_PLOT_POINTS = 5000
    if len(excel_jitters_ms) > MAX_PLOT_POINTS:
        print(f"    (Flow has {len(excel_jitters_ms)} jitter points, downsampling to {MAX_PLOT_POINTS} for plotting)")
        indices = np.linspace(0, len(excel_jitters_ms) - 1, MAX_PLOT_POINTS, dtype=int)
        plot_jitters_ms = [excel_jitters_ms[i] for i in indices]
        plot_arrival_times_for_jitter = [excel_arrival_times_for_jitter[i] for i in indices]
        plot_packet_indices = [excel_packet_indices[i] for i in indices]
    else:
        plot_jitters_ms = excel_jitters_ms
        plot_arrival_times_for_jitter = excel_arrival_times_for_jitter
        plot_packet_indices = excel_packet_indices

    # --- Create Figure and Subplots ---
    fig = make_subplots(
        rows=2, cols=1,
        shared_xaxes=False,
        subplot_titles=("Jitter Between Consecutive Packets", "Jitter vs. Arrival Time"),
        vertical_spacing=0.25
    )

    # Subplot 1: Jitter vs. Packet Pair (using plot data)
    fig.add_trace(go.Scatter(
        x=plot_packet_indices, y=plot_jitters_ms, mode='lines+markers', name='Jitter',
        hovertemplate='Packets: %{x}<br>Jitter: %{y:.4f} ms'
    ), row=1, col=1)

    # Subplot 2: Jitter vs. Arrival Time (using plot data)
    fig.add_trace(go.Scatter(
        x=plot_arrival_times_for_jitter, y=plot_jitters_ms, mode='markers', name='Jitter vs. Time',
        hovertemplate='Arrival Time: %{x:.6f} s<br>Jitter: %{y:.4f} ms',
        marker=dict(color='darkorange')
    ), row=2, col=1)

    fig.update_layout(
        height=800,
        title=f"Jitter per Packet for {traffic_type}: {source} -> {dest} (Flow: {flow_id})",
        hovermode='x unified'
    )
    fig.update_xaxes(title_text="Packet Pair", row=1, col=1)
    fig.update_yaxes(title_text="Jitter (ms)", row=1, col=1)
    fig.update_xaxes(title_text="Arrival Time (s)", row=2, col=1)
    fig.update_yaxes(title_text="Jitter (ms)", row=2, col=1)

    # --- Save plot and data to files ---
    safe_source = source.replace('_PB', '').replace('_SB', '')
    safe_flow_id = str(flow_id).replace('PTP ', '').replace(' Message', '').replace(' ', '')
    safe_traffic_type = traffic_type.replace(' (PB)', '').replace(' (SB)', '')
    folder_name = f"{safe_traffic_type}_{safe_source}_{safe_flow_id}_{dest}"

    plot_dir = os.path.join("Results", "Detailed_Plots", "Flow_Plots", folder_name)
    os.makedirs(plot_dir, exist_ok=True)

    html_filename = os.path.join(plot_dir, f"jitter_graph_{folder_name}.html")
    fig.write_html(html_filename)

    excel_filename = os.path.join(plot_dir, f"jitter_data_{folder_name}.xlsx")
    try:
        with pd.ExcelWriter(excel_filename, engine='xlsxwriter') as writer:
            pd.DataFrame({'Packet_Pair': excel_packet_indices, 'Jitter_ms': excel_jitters_ms}).to_excel(writer, sheet_name='Jitter_per_Pair', index=False)
            pd.DataFrame({'Arrival_Time_s': excel_arrival_times_for_jitter, 'Jitter_ms': excel_jitters_ms}).to_excel(writer, sheet_name='Jitter_vs_Time', index=False)
    except PermissionError:
        print(f"[ERROR] Could not write to {excel_filename}. File might be open.")

    print(f" -> Jitter graph (HTML) and data (Excel) have been saved in: {plot_dir}")

    fig.show(renderer="browser")

def plot_lost_packets_per_flow(flow_id_str, lost_packets, sim_time):
    """
    Generates a histogram of lost packets over time for a single flow and saves the data.
    """
    if not lost_packets:
        print(f"No packets lost for flow '{flow_id_str}'. Skipping loss plot.")
        return

    _, source, traffic_type, flow_id, dest = flow_id_str.split('|')

    fig = go.Figure()

    lost_times = [p[-1] for p in lost_packets]
    fig.add_trace(go.Histogram(
        x=lost_times,
        xbins=dict(start=0, end=sim_time, size=0.001), # 1ms bins
        name='Lost Packets',
        marker_color='crimson',
        hovertemplate='Time: %{x:.3f}s<br>Lost Count: %{y}'
    ))

    fig.update_layout(
        title=f"Packet Loss over Time for {traffic_type}: {source} -> {dest} (Flow: {flow_id})",
        xaxis_title="Time (s)",
        yaxis_title="Lost Packet Count (in 1ms bins)",
        hovermode='x unified'
    )

    # --- Save plot and data to files ---
    safe_source = source.replace('_PB', '').replace('_SB', '')
    safe_flow_id = str(flow_id).replace('PTP ', '').replace(' Message', '').replace(' ', '')
    safe_traffic_type = traffic_type.replace(' (PB)', '').replace(' (SB)', '')
    folder_name = f"{safe_traffic_type}_{safe_source}_{safe_flow_id}_{dest}"

    plot_dir = os.path.join("Results", "Detailed_Plots", "Flow_Plots", folder_name)
    os.makedirs(plot_dir, exist_ok=True)

    # Save interactive graph
    html_filename = os.path.join(plot_dir, f"loss_graph_{folder_name}.html")
    fig.write_html(html_filename)

    # Save data to Excel
    excel_filename = os.path.join(plot_dir, f"loss_data_{folder_name}.xlsx")
    try:
        # Create a DataFrame from the list of lost packet tuples
        # The columns are based on the packet structure
        columns = ['Size', 'VLAN', 'Priority', 'Source', 'Type', 'Flow_ID', 'Route', '...data', 'Timestamp']
        # Adjust column names based on actual packet structure if it differs
        df_lost = pd.DataFrame(lost_packets)
        # A more generic way if structure varies
        df_lost.columns = [f'Col_{i}' for i in range(df_lost.shape[1])]
        df_lost.to_excel(excel_filename, sheet_name='Lost_Packets', index=False)
    except PermissionError:
        print(f"[ERROR] Could not write to {excel_filename}. File might be open.")

    print(f" -> Packet Loss graph (HTML) and data (Excel) have been saved in: {plot_dir}")

    fig.show(renderer="browser")


def plot_selected_kpis(
    selected_links,
    selected_metrics,
                       pb_arrived, sb_arrived, 
                       pb_in_queues, sb_in_queues, 
                       pb_out_queues, sb_out_queues,
                       pb_in_th, sb_in_th,
                       pb_out_th, sb_out_th,
                       sim_time,
                       pb_equipment_info,
                       sb_equipment_info):
    """
    Generates plots only for the links and metrics selected by the user.
    """
    # --- Plot Queue Sizes ---
    if selected_metrics.get('queue'):
        print("Plotting selected queue depths...")
        all_in_queues = {f"{k}_PB": v for k, v in pb_in_queues.items()}
        all_in_queues.update({f"{k}_SB": v for k, v in sb_in_queues.items()})
        all_out_queues = {f"{k}_PB": v for k, v in pb_out_queues.items()}
        all_out_queues.update({f"{k}_SB": v for k, v in sb_out_queues.items()})

        for link_name in selected_links:
            in_log = all_in_queues.get(link_name)
            out_log = all_out_queues.get(link_name)
            plot_queue_depth_subplots(link_name, in_log, out_log, sim_time)

    # --- Plot Throughput ---
    if selected_metrics.get('throughput'):
        print("Plotting selected throughput...")
        # The raw logs from simulation use equipment names without suffixes. We add them here.
        all_in_throughput = {f"{k}_PB": v for k, v in pb_in_th.items()}
        all_in_throughput.update({f"{k}_SB": v for k, v in sb_in_th.items()})
        all_out_throughput = {f"{k}_PB": v for k, v in pb_out_th.items()}
        all_out_throughput.update({f"{k}_SB": v for k, v in sb_out_th.items()})

        for link_name in selected_links:
            # Now link_name from selected_links will have the _PB or _SB suffix
            in_log = all_in_throughput.get(link_name)
            out_log = all_out_throughput.get(link_name)

            # Determine the link capacity for the current link
            link_capacity = None
            base_link_name = link_name.replace('_PB', '').replace('_SB', '')
            if '_PB' in link_name and base_link_name in pb_equipment_info:
                link_capacity = pb_equipment_info[base_link_name][1]
            elif '_SB' in link_name and base_link_name in sb_equipment_info:
                link_capacity = sb_equipment_info[base_link_name][1]

            plot_throughput_subplots(link_name, in_log, out_log, sim_time, link_capacity)

def plot_selected_flows(
    selected_flows, selected_metrics, sim_time,
    pb_arrived, sb_arrived, 
    pb_lost_by_flow, sb_lost_by_flow):
    """
    Finds the packets for each selected flow and calls the plotting function.
    """
    if not selected_flows or not any(selected_metrics.values()):
        return

    print("\n--- Generating detailed plots for selected flows ---")

    for flow_id_str in selected_flows:
        print(f"Processing flow: '{flow_id_str}'")

        # The new format is: Bus|SuffixedSource|TrafficType|FlowID|Destination
        parts = flow_id_str.split('|')
        if len(parts) != 5:
            print(f"WARNING: Flow ID '{flow_id_str}' has an unexpected format. Skipping.")
            continue
        
        bus_name, suffixed_source, traffic_type, flow_id_from_ui, destination = parts
        
        # Determine which set of arrived packets to search based on the bus name
        if "PB" in bus_name:
            arrived_packets_source = pb_arrived
            lost_by_flow_source = pb_lost_by_flow
        elif "SB" in bus_name:
            arrived_packets_source = sb_arrived
            lost_by_flow_source = sb_lost_by_flow
        else:
            print(f"WARNING: Unknown bus '{bus_name}' in flow ID. Skipping.")
            continue

        # Get the source name without the suffix (_PB or _SB)
        source = suffixed_source.replace('_PB', '').replace('_SB', '')

        # --- Find matching packets ---
        if "PTP" in traffic_type:
            # For PTP, filter packets that arrived at the specific selected destination.
            packets_at_dest = arrived_packets_source.get(destination, [])
            # The actual packet type (p[4]) is the full message name, which is stored in flow_id_from_ui.
            # The 'traffic_type' variable is just the generic "PTP".
            flow_packets = [p for p in packets_at_dest if p[3] == source and p[4] == flow_id_from_ui]
        else:
            # For unicast/multicast (SV, GOOSE), find packets at the specific destination.
            packets_at_dest = arrived_packets_source.get(destination, [])
            flow_packets = [p for p in packets_at_dest if p[3] == source and p[4] == traffic_type and str(p[5]) == flow_id_from_ui]

        # Find all lost packets for this specific flow path using the pre-calculated dictionary
        try:
            flow_key = (source, traffic_type, int(flow_id_from_ui), destination)
        except ValueError: # For PTP, flow_id_from_ui is a string (the message type)
            # For lost PTP packets, the key was created with the message type as the ID.
            flow_key = (source, traffic_type, flow_id_from_ui, destination)
        flow_lost_packets = lost_by_flow_source.get(flow_key, [])

        if selected_metrics.get('delay'):
            plot_delay_per_flow(flow_id_str, flow_packets)
        if selected_metrics.get('jitter'):
            plot_jitter_per_flow(flow_id_str, flow_packets)
        if selected_metrics.get('loss'):
            plot_lost_packets_per_flow(flow_id_str, flow_lost_packets, sim_time)

def save_kpis_to_excel(
    filename,
    th_in, delay_in,
    th_out, delay_out,
    processing_time,
    switch_queue_sizes,
    port_in_queue_sizes,
    port_out_queue_sizes,
    flow_kpis,
):
    """
    Takes all calculated KPI variables for a bus (PB or SB)
    and saves them into different sheets of an Excel file.
    """
    print(f"\nCreating Excel file: {filename}...")
    
    with pd.ExcelWriter(filename, engine='xlsxwriter') as writer:
        
        # --- Sheets 1 & 2: Throughput (Input and Output) ---
        df_th_in = pd.DataFrame.from_dict(th_in, orient='index').reset_index()
        df_th_in = df_th_in.rename(columns={'level_0': 'From', 'level_1': 'To'})
        df_th_in.to_excel(writer, sheet_name='Input_Throughput_Mbps', index=False)

        df_th_out = pd.DataFrame.from_dict(th_out, orient='index').reset_index()
        df_th_out = df_th_out.rename(columns={'level_0': 'From', 'level_1': 'To'})
        df_th_out.to_excel(writer, sheet_name='Output_Throughput_Mbps', index=False)

        # --- Sheets 3 & 4: Delay (Input and Output) in microseconds ---
        delay_in_us = {k: v * 1_000_000 for k, v in delay_in.items()}
        df_delay_in = pd.DataFrame(delay_in_us.items(), columns=['Link', 'Delay_us'])
        df_delay_in.to_excel(writer, sheet_name='Input_Delay_us', index=False)

        delay_out_us = {k: v * 1_000_000 for k, v in delay_out.items()}
        df_delay_out = pd.DataFrame(delay_out_us.items(), columns=['Link', 'Delay_us'])
        df_delay_out.to_excel(writer, sheet_name='Output_Delay_us', index=False)

        # --- Sheet 5: Processing Time in microseconds ---
        proc_us = {k: v * 1_000_000 for k, v in processing_time.items()}
        df_proc = pd.DataFrame(proc_us.items(), columns=['Switch', 'Processing_Time_us'])
        df_proc.to_excel(writer, sheet_name='Processing_Time_us', index=False)

        # --- Sheets 6, 7 & 8: Average Queue Sizes (Switch, Input/Output Ports) ---
        queue_cols = [f'Priority {i+1}' for i in range(7)] + ['Total_Bytes']
        df_queue_sw = pd.DataFrame.from_dict(switch_queue_sizes, orient='index', columns=queue_cols)
        df_queue_sw.index.name = 'Switch'
        df_queue_sw.to_excel(writer, sheet_name='Avg_Switch_Queue_Size')

        df_queue_in = pd.DataFrame.from_dict(port_in_queue_sizes, orient='index', columns=queue_cols)
        df_queue_in.index.name = 'Port'
        df_queue_in.to_excel(writer, sheet_name='Avg_Input_Port_Queue_Size')

        df_queue_out = pd.DataFrame.from_dict(port_out_queue_sizes, orient='index', columns=queue_cols)
        df_queue_out.index.name = 'Port'
        df_queue_out.to_excel(writer, sheet_name='Avg_Output_Port_Queue_Size')

        # --- Sheet 9: KPIs per Flow (including PLR) ---
        flows_flat = []
        for flow_id, data in flow_kpis.items():
            # Deconstruct the flow_id to get Traffic_Type, Equipment, etc.
            parts = flow_id.split(' | ') # Format: "Traffic Type | Source -> Dest | Flow/Msg ID"
            traffic_type_full, _, specific_id = parts

            # --- PTP Flow Consolidation ---
            # For PTP, simplify the display in the Excel sheet.
            if "PTP" in traffic_type_full:
                traffic_type = "PTP"
                specific_id = traffic_type_full.replace("PTP ", "").replace(" Message", "") # e.g., "Announce"
            else:
                traffic_type = traffic_type_full

            row = {
                'Traffic_Type': traffic_type,
                'Flow_or_Msg_ID': specific_id,
                'Source': data['source'],
                'Destination': data['destination'],
                'Received_Count': data['received_count'], # This comes from the analysis function
                'Lost_Count': data['lost_count'],
                'PLR_Total': data['PLR_total'], # PLR_Input and PLR_Output are deprecated
                'Throughput_Mbps': data['throughput_mbps'],
                'Average_Delay_us': data['average_delay_us'],
                'Max_Delay_us': data['max_delay_us'],
                'Average_Jitter_us': data['average_jitter_us'],
                'Max_Jitter_us': data['max_jitter_us']
            }
            flows_flat.append(row)

        if flows_flat:
            # Define the exact column order for the report
            column_order = [
                'Traffic_Type',
                'Flow_or_Msg_ID',
                'Source',
                'Destination',
                'Received_Count',
                'Lost_Count',
                'PLR_Total', 'Throughput_Mbps', 'Average_Delay_us', 'Max_Delay_us',
                'Average_Jitter_us', 'Max_Jitter_us'
            ]
            df_kpis_flow = pd.DataFrame(flows_flat, columns=column_order)
            df_kpis_flow.to_excel(writer, sheet_name='KPIs_per_Flow', index=False)
            # Format PLR columns as percentages
            workbook = writer.book
            worksheet = writer.sheets['KPIs_per_Flow']
            percent_format = workbook.add_format({'num_format': '0.00%'}) # Format for percentage
            worksheet.set_column('G:G', None, percent_format) # Adjust column range for formatting

    print(f"File {filename} saved successfully!")


def calculate_and_save_kpis(bus_name, sim_time, equipment_info, switch_names,
                            input_throughput, input_delays, output_throughput, output_delays,
                            processing_log, switch_queue_log, input_port_queue_log, output_port_queue_log,
                            arrived_packets, lost_input, lost_output, traffic_dfs,
                            run_label=None):
    """
    Calculates all KPIs for a given bus and saves them to an Excel file.
    This function encapsulates the analysis and reporting steps to avoid code duplication.
    If run_label is provided (e.g. 'run_1'), the output file is named KPIs_{bus_name}_{run_label}.xlsx.
    """
    print(f"\n--- Calculating KPIs for {bus_name} ---")

    # Calculate all KPIs using the analysis module
    th_in, delay_in = analysis.calculate_throughput_and_delay(input_throughput, input_delays, equipment_info, switch_names, sim_time, direction='input', bus_suffix=bus_name)
    th_out, delay_out = analysis.calculate_throughput_and_delay(output_throughput, output_delays, equipment_info, switch_names, sim_time, direction='output', bus_suffix=bus_name)
    proc_time = analysis.calculate_average_processing_time(processing_log)
    queue_size_sw = analysis.calculate_average_queue_size(switch_queue_log)
    queue_size_port_in = analysis.calculate_average_port_queue_size(input_port_queue_log, equipment_info, switch_names, bus_suffix=bus_name)
    queue_size_port_out = analysis.calculate_average_port_queue_size(output_port_queue_log, equipment_info, switch_names, bus_suffix=bus_name)
    flow_kpis, lost_by_flow = analysis.calculate_flow_kpis(arrived_packets, lost_input, lost_output, equipment_info, switch_names, traffic_dfs)

    # Create a "Results" directory if it doesn't exist
    results_dir = "Results"
    os.makedirs(results_dir, exist_ok=True)

    # Build filename: include run label when provided
    if run_label is not None:
        filename = os.path.join(results_dir, f'KPIs_{bus_name}_{run_label}.xlsx')
    else:
        filename = os.path.join(results_dir, f'KPIs_{bus_name}.xlsx')

    try:
        save_kpis_to_excel(filename, th_in, delay_in, th_out, delay_out, proc_time,
                           queue_size_sw, queue_size_port_in, queue_size_port_out, flow_kpis)
    except PermissionError:
        print(f"\n[ERROR] Could not write to the results file: {filename}")
        print("Please make sure the file is not open in another program (like Excel).")
        print(f"Skipping KPI file generation for {bus_name}.")

    # Return all calculated KPIs (flow_kpis and proc_time are needed for aggregate export)
    return th_in, delay_in, th_out, delay_out, flow_kpis, proc_time, lost_by_flow


def save_aggregate_kpis(bus_name, all_kpis, base_seed):
    """
    Combines KPI results from multiple simulation runs into a single aggregate Excel file.
    Each sheet contains per-run values plus Mean, Std, Min, Max statistics.

    Args:
        bus_name (str): 'PB' or 'SB'.
        all_kpis (list): List of tuples returned by calculate_and_save_kpis, one per run.
                         Each tuple: (th_in, delay_in, th_out, delay_out, flow_kpis, proc_time, lost_by_flow)
        base_seed (int): The base random seed; run i used seed base_seed + i.
    """
    n_runs = len(all_kpis)
    run_labels = [f'Run_{i + 1}' for i in range(n_runs)]
    seeds = [base_seed + i for i in range(n_runs)]

    results_dir = "Results"
    os.makedirs(results_dir, exist_ok=True)
    filename = os.path.join(results_dir, f'KPIs_{bus_name}_aggregate.xlsx')
    print(f"\nCreating aggregate KPI file: {filename}...")

    def _add_stats(df, run_cols):
        """Append Mean, Std (sample, ddof=1), Min, Max columns across run columns."""
        numeric = df[run_cols].apply(pd.to_numeric, errors='coerce')
        df['Mean'] = numeric.mean(axis=1)
        df['Std']  = numeric.std(axis=1, ddof=1)
        df['Min']  = numeric.min(axis=1)
        df['Max']  = numeric.max(axis=1)
        return df

    with pd.ExcelWriter(filename, engine='xlsxwriter') as writer:

        # --- Sheet: Run_Summary ---
        pd.DataFrame({'Run': run_labels, 'Seed': seeds}).to_excel(
            writer, sheet_name='Run_Summary', index=False)

        # --- Helper: aggregate a dict-of-dicts throughput KPI across runs ---
        def _aggregate_throughput(th_key_idx):
            """th_key_idx: 0 = th_in, 2 = th_out"""
            frames = []
            for i, kpi in enumerate(all_kpis):
                th = kpi[th_key_idx]
                df = pd.DataFrame.from_dict(th, orient='index').reset_index()
                df = df.rename(columns={'level_0': 'From', 'level_1': 'To'})
                id_vars = ['From', 'To']
                value_vars = [c for c in df.columns if c not in id_vars]
                df_long = df.melt(id_vars=id_vars, value_vars=value_vars,
                                  var_name='Priority', value_name=run_labels[i])
                df_long = df_long.set_index(['From', 'To', 'Priority'])
                frames.append(df_long)
            if not frames:
                return pd.DataFrame()
            agg = pd.concat(frames, axis=1).reset_index()
            return _add_stats(agg, run_labels)

        # --- Sheet: Input_Throughput_Mbps ---
        df_th_in = _aggregate_throughput(0)
        if not df_th_in.empty:
            df_th_in.to_excel(writer, sheet_name='Input_Throughput_Mbps', index=False)

        # --- Sheet: Output_Throughput_Mbps ---
        df_th_out = _aggregate_throughput(2)
        if not df_th_out.empty:
            df_th_out.to_excel(writer, sheet_name='Output_Throughput_Mbps', index=False)

        # --- Helper: aggregate a dict-of-scalars delay KPI across runs ---
        def _aggregate_delay(delay_key_idx):
            """delay_key_idx: 1 = delay_in, 3 = delay_out (values in seconds → convert to µs)"""
            frames = []
            for i, kpi in enumerate(all_kpis):
                delay = kpi[delay_key_idx]
                delay_us = {k: v * 1_000_000 for k, v in delay.items()}
                df = pd.DataFrame(delay_us.items(), columns=['Link', run_labels[i]])
                df = df.set_index('Link')
                frames.append(df)
            if not frames:
                return pd.DataFrame()
            agg = pd.concat(frames, axis=1).reset_index()
            return _add_stats(agg, run_labels)

        # --- Sheet: Input_Delay_us ---
        df_delay_in = _aggregate_delay(1)
        if not df_delay_in.empty:
            df_delay_in.to_excel(writer, sheet_name='Input_Delay_us', index=False)

        # --- Sheet: Output_Delay_us ---
        df_delay_out = _aggregate_delay(3)
        if not df_delay_out.empty:
            df_delay_out.to_excel(writer, sheet_name='Output_Delay_us', index=False)

        # --- Sheet: Processing_Time_us ---
        proc_frames = []
        for i, kpi in enumerate(all_kpis):
            proc_time = kpi[5]
            proc_us = {k: v * 1_000_000 for k, v in proc_time.items()}
            df = pd.DataFrame(proc_us.items(), columns=['Switch', run_labels[i]])
            df = df.set_index('Switch')
            proc_frames.append(df)
        if proc_frames:
            df_proc = pd.concat(proc_frames, axis=1).reset_index()
            df_proc = _add_stats(df_proc, run_labels)
            df_proc.to_excel(writer, sheet_name='Processing_Time_us', index=False)

        # --- Sheet: KPIs_per_Flow ---
        flow_metrics = [
            'received_count', 'lost_count', 'PLR_total', 'throughput_mbps',
            'average_delay_us', 'max_delay_us', 'average_jitter_us', 'max_jitter_us'
        ]

        # Collect all flow IDs present across all runs
        all_flow_ids = []
        seen = set()
        for kpi in all_kpis:
            for fid in kpi[4]:
                if fid not in seen:
                    all_flow_ids.append(fid)
                    seen.add(fid)

        flow_rows = []
        for flow_id_str in all_flow_ids:
            parts = flow_id_str.split(' | ')
            if len(parts) != 3:
                continue  # Skip any malformed flow ID strings
            traffic_type_full, _, specific_id = parts
            if "PTP" in traffic_type_full:
                traffic_type = "PTP"
                specific_id = traffic_type_full.replace("PTP ", "").replace(" Message", "")
            else:
                traffic_type = traffic_type_full

            source, destination = '', ''
            for kpi in all_kpis:
                if flow_id_str in kpi[4]:
                    source = kpi[4][flow_id_str]['source']
                    destination = kpi[4][flow_id_str]['destination']
                    break

            row = {
                'Traffic_Type': traffic_type,
                'Flow_or_Msg_ID': specific_id,
                'Source': source,
                'Destination': destination,
            }

            for metric in flow_metrics:
                vals = []
                for i, kpi in enumerate(all_kpis):
                    val = kpi[4].get(flow_id_str, {}).get(metric, float('nan'))
                    row[f'{metric}_{run_labels[i]}'] = val
                    vals.append(val)
                vals_clean = [v for v in vals if not (isinstance(v, float) and np.isnan(v))]
                row[f'{metric}_Mean'] = np.mean(vals_clean)           if vals_clean else float('nan')
                row[f'{metric}_Std']  = np.std(vals_clean, ddof=1)    if len(vals_clean) > 1 else float('nan')
                row[f'{metric}_Min']  = min(vals_clean)               if vals_clean else float('nan')
                row[f'{metric}_Max']  = max(vals_clean)               if vals_clean else float('nan')

            flow_rows.append(row)

        if flow_rows:
            df_flows = pd.DataFrame(flow_rows)
            df_flows.to_excel(writer, sheet_name='KPIs_per_Flow', index=False)

    print(f"Aggregate file {filename} saved successfully!")