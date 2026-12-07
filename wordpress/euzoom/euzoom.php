<?php
/**
 * Plugin Name: EuZoom
 * Description: Zoomable viewer for gigapixel astronomical images (tile pyramids made by euzoom_tiler.py) with WCS cursor readout and SIMBAD / NED overlays.
 * Version:     0.1.0
 * License:     MIT
 * Requires at least: 5.8
 * Requires PHP: 7.4
 *
 * Usage:  [euzoom name="TILE102018211" height="650px" catalogs="simbad,ned" title="My field"]
 *         [euzoom src="https://example.org/any/tiles/folder/"]
 * Tiles:  upload the output folder of euzoom_tiler.py to wp-content/uploads/euzoom/<name>/ (SFTP/rsync).
 */
if ( ! defined( 'ABSPATH' ) ) { exit; }

define( 'EUZOOM_VERSION', '0.1.0' );
define( 'EUZOOM_URL', plugin_dir_url( __FILE__ ) );

function euzoom_register_assets() {
	wp_register_script( 'euzoom', EUZOOM_URL . 'assets/euzoom.js', array(), EUZOOM_VERSION, true );
	wp_register_script( 'euzoom-block', EUZOOM_URL . 'assets/block.js',
		array( 'wp-blocks', 'wp-element', 'wp-block-editor', 'wp-components', 'wp-server-side-render' ), EUZOOM_VERSION, true );
}
add_action( 'init', 'euzoom_register_assets' );

/** Base URL + dir of the default dataset location. */
function euzoom_uploads() {
	$u = wp_get_upload_dir();
	return array( 'url' => trailingslashit( $u['baseurl'] ) . 'euzoom/', 'dir' => trailingslashit( $u['basedir'] ) . 'euzoom/' );
}

/** Render the viewer container (shared by shortcode and block). */
function euzoom_render( $atts ) {
	$a = shortcode_atts( array(
		'name' => '', 'src' => '', 'height' => '600px', 'catalogs' => 'simbad,ned', 'title' => '', 'max_rows' => '',
	), $atts, 'euzoom' );

	if ( $a['src'] !== '' ) {
		$src = esc_url_raw( $a['src'] );
	} else {
		$name = preg_replace( '/[^A-Za-z0-9._-]/', '', $a['name'] );
		if ( $name === '' || $name === '.' || $name === '..' ) {
			return '<p class="euzoom-error">[euzoom] needs a name="..." or src="..." attribute.</p>';
		}
		$src = euzoom_uploads()['url'] . $name . '/';
	}
	if ( $src === '' ) { return '<p class="euzoom-error">[euzoom] invalid src.</p>'; }

	// height: digits + unit only (px, vh, em, rem, %)
	$height = preg_match( '/^\d{2,4}(\.\d+)?(px|vh|em|rem|%)$/', $a['height'] ) ? $a['height'] : '600px';
	$cats   = implode( ',', array_intersect( array_map( 'trim', explode( ',', strtolower( $a['catalogs'] ) ) ), array( 'simbad', 'ned' ) ) );

	wp_enqueue_script( 'euzoom' );
	$attrs = array(
		'data-euzoom'      => '',
		'data-src'          => $src,
		'data-height'       => $height,
		'data-catalogs'     => $cats,
		'data-proxy'        => esc_url_raw( rest_url( 'euzoom/v1/tap' ) ),
		'data-proxy-first'  => get_option( 'euzoom_proxy_first', '1' ) === '1' ? '1' : '0',
	);
	if ( $a['title'] !== '' ) { $attrs['data-title'] = $a['title']; }
	if ( ctype_digit( (string) $a['max_rows'] ) && $a['max_rows'] !== '' ) { $attrs['data-max-rows'] = $a['max_rows']; }
	$html = '';
	foreach ( $attrs as $k => $v ) { $html .= ' ' . $k . ( $v === '' ? '' : '="' . esc_attr( $v ) . '"' ); }
	return '<div class="euzoom-wrap"><div' . $html . '></div><noscript>JavaScript is required to view this image.</noscript></div>';
}
add_shortcode( 'euzoom', 'euzoom_render' );

/* ---- Gutenberg block (server-side rendered, no build step) ---- */
function euzoom_register_block() {
	register_block_type( 'euzoom/viewer', array(
		'editor_script'   => 'euzoom-block',
		'render_callback' => 'euzoom_render',
		'attributes'      => array(
			'name'     => array( 'type' => 'string', 'default' => '' ),
			'src'      => array( 'type' => 'string', 'default' => '' ),
			'height'   => array( 'type' => 'string', 'default' => '600px' ),
			'catalogs' => array( 'type' => 'string', 'default' => 'simbad,ned' ),
			'title'    => array( 'type' => 'string', 'default' => '' ),
		),
	) );
}
add_action( 'init', 'euzoom_register_block' );

/* ---- Catalog proxy: same-origin access to SIMBAD / NED TAP (avoids CORS problems, caches answers) ---- */
add_action( 'rest_api_init', function () {
	register_rest_route( 'euzoom/v1', '/tap', array(
		'methods'             => 'POST',
		'callback'            => 'euzoom_tap_proxy',
		'permission_callback' => '__return_true',
		'args'                => array( 'service' => array( 'required' => true, 'enum' => array( 'simbad', 'ned' ) ) ),
	) );
} );

function euzoom_tap_proxy( WP_REST_Request $req ) {
	$endpoints = array(
		'simbad' => 'https://simbad.cds.unistra.fr/simbad/sim-tap/sync',
		'ned'    => 'https://ned.ipac.caltech.edu/tap/sync',
	);
	$service = $req->get_param( 'service' );
	$query   = (string) $req->get_param( 'QUERY' );
	if ( ! isset( $endpoints[ $service ] ) || strlen( $query ) > 2000 || ! preg_match( '/^\s*SELECT\s/i', $query ) || preg_match( '/;|--/', $query ) ) {
		return new WP_REST_Response( 'bad request', 400 );
	}
	$body = array( 'REQUEST' => 'doQuery', 'LANG' => 'ADQL', 'FORMAT' => 'csv', 'QUERY' => $query );
	$max  = $req->get_param( 'MAXREC' );
	if ( $max !== null && ctype_digit( (string) $max ) ) { $body['MAXREC'] = min( 20000, (int) $max ); }

	$key = 'euz_' . md5( $service . '|' . wp_json_encode( $body ) );
	$csv = get_transient( $key );
	if ( $csv === false ) {
		$res = wp_remote_post( $endpoints[ $service ], array( 'timeout' => 60, 'body' => $body, 'headers' => array( 'Accept' => 'text/csv' ) ) );
		if ( is_wp_error( $res ) ) { return new WP_REST_Response( $res->get_error_message(), 502 ); }
		$code = wp_remote_retrieve_response_code( $res );
		$csv  = wp_remote_retrieve_body( $res );
		if ( $code !== 200 ) { return new WP_REST_Response( 'upstream HTTP ' . $code, $code === 400 ? 400 : 502 ); }
		set_transient( $key, $csv, DAY_IN_SECONDS );
	}
	// Send raw CSV (bypass JSON encoding of the REST response).
	add_filter( 'rest_pre_serve_request', function ( $served ) use ( $csv ) {
		header( 'Content-Type: text/csv; charset=utf-8' );
		echo $csv; // phpcs:ignore WordPress.Security.EscapeOutput -- CSV passthrough, not HTML
		return true;
	} );
	return new WP_REST_Response( null, 200 );
}

/* ---- Settings page: list datasets found in uploads/euzoom ---- */
add_action( 'admin_menu', function () {
	add_options_page( 'EuZoom', 'EuZoom', 'manage_options', 'euzoom', 'euzoom_settings_page' );
} );
add_action( 'admin_init', function () {
	register_setting( 'euzoom', 'euzoom_proxy_first', array( 'type' => 'string', 'sanitize_callback' => function ( $v ) { return $v === '1' ? '1' : '0'; }, 'default' => '1' ) );
} );
function euzoom_settings_page() {
	if ( ! current_user_can( 'manage_options' ) ) { return; }
	$up = euzoom_uploads();
	echo '<div class="wrap"><h1>EuZoom</h1>';
	echo '<form method="post" action="options.php">'; settings_fields( 'euzoom' );
	echo '<p><label><input type="checkbox" name="euzoom_proxy_first" value="1" ' . checked( get_option( 'euzoom_proxy_first', '1' ), '1', false ) . '> Query SIMBAD/NED through this server (cached, no CORS issues). Untick to let visitors\' browsers query them directly.</label></p>';
	submit_button(); echo '</form>';
	echo '<h2>Datasets in <code>' . esc_html( str_replace( ABSPATH, '', $up['dir'] ) ) . '</code></h2>';
	$found = glob( $up['dir'] . '*/info.json' );
	if ( ! $found ) {
		echo '<p>None yet. Create tiles with <code>euzoom-tiler image.tif out_dir</code> and upload <code>out_dir</code> to this location.</p>';
	} else {
		echo '<table class="widefat striped" style="max-width:800px"><thead><tr><th>Name</th><th>Size</th><th>WCS</th><th>Shortcode</th></tr></thead><tbody>';
		foreach ( $found as $f ) {
			$name = basename( dirname( $f ) );
			$info = json_decode( (string) file_get_contents( $f ), true );
			printf( '<tr><td>%s</td><td>%s</td><td>%s</td><td><code>[euzoom name="%s"]</code></td></tr>', esc_html( $name ),
				isset( $info['width'] ) ? esc_html( $info['width'] . ' × ' . $info['height'] ) : '?', ! empty( $info['wcs'] ) ? 'yes' : 'no', esc_html( $name ) );
		}
		echo '</tbody></table>';
	}
	echo '</div>';
}
