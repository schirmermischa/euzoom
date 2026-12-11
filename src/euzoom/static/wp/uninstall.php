<?php
/** Removes what EuZoom stored in the database (options and cached catalogue answers) when the plugin is deleted. */
if ( ! defined( 'WP_UNINSTALL_PLUGIN' ) ) { exit; }

delete_option( 'euzoom_proxy_first' );
delete_option( 'euzoom_src_hosts' );
global $wpdb;
$wpdb->query( $wpdb->prepare(
	"DELETE FROM {$wpdb->options} WHERE option_name LIKE %s OR option_name LIKE %s",
	$wpdb->esc_like( '_transient_euz_' ) . '%',
	$wpdb->esc_like( '_transient_timeout_euz_' ) . '%'
) );
