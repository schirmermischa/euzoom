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
require_once __DIR__ . '/tapguard.php';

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

/**
 * May the viewer load tiles from this URL? Same site (also relative URLs) and the hosts listed in Settings > EuZoom.
 * Anyone who can edit a post can write [euzoom src="..."]; without this check they could make every visitor's browser
 * load images and info.json from a server of their choice.
 */
function euzoom_src_allowed( $src ) {
	if ( preg_match( '#^/(?!/)#', $src ) ) { return true; }
	$p = wp_parse_url( $src );
	if ( empty( $p['host'] ) || empty( $p['scheme'] ) || ! in_array( strtolower( $p['scheme'] ), array( 'http', 'https' ), true ) ) { return false; }
	$host  = strtolower( $p['host'] );
	$mine  = array_filter( array( wp_parse_url( home_url(), PHP_URL_HOST ), wp_parse_url( site_url(), PHP_URL_HOST ) ) );
	$extra = preg_split( '/[\s,]+/', strtolower( (string) get_option( 'euzoom_src_hosts', '' ) ), -1, PREG_SPLIT_NO_EMPTY );
	return in_array( $host, array_map( 'strtolower', array_merge( $mine, $extra ) ), true );
}

/** Render the viewer container (shared by shortcode and block). */
function euzoom_render( $atts ) {
	$a = shortcode_atts( array(
		'name' => '', 'src' => '', 'height' => '600px', 'catalogs' => 'simbad,ned', 'title' => '', 'max_rows' => '', 'euclid_table' => '',
	), $atts, 'euzoom' );

	if ( $a['src'] !== '' ) {
		$src = esc_url_raw( $a['src'] );
		if ( $src !== '' && ! euzoom_src_allowed( $src ) ) {
			return '<p class="euzoom-error">[euzoom] src must point to this site or to a host listed under Settings &rsaquo; EuZoom.</p>';
		}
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
	$cats   = implode( ',', array_intersect( array_map( 'trim', explode( ',', strtolower( $a['catalogs'] ) ) ), array( 'simbad', 'ned', 'euclid' ) ) );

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
	$et = preg_replace( '/[^A-Za-z0-9_.,]/', '', $a['euclid_table'] );
	if ( $et !== '' ) { $attrs['data-euclid-table'] = $et; }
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
		'args'                => array( 'service' => array( 'required' => true, 'enum' => array( 'simbad', 'ned', 'euclid', 'nedlookup' ) ) ),
	) );
} );

/** Client address for rate limiting: REMOTE_ADDR only (X-Forwarded-For can be forged); behind a reverse proxy filter `euzoom_client_ip`. */
function euzoom_client_ip() {
	return (string) apply_filters( 'euzoom_client_ip', isset( $_SERVER['REMOTE_ADDR'] ) ? wp_unslash( $_SERVER['REMOTE_ADDR'] ) : '' );
}

/** Fixed-window rate limit per client and for the whole site (requests per minute). Returns true if the request may go on. */
function euzoom_rate_ok() {
	$win    = (int) floor( time() / 60 );
	$limits = array(
		'euz_rl_' . md5( euzoom_client_ip() ) . '_' . $win => (int) apply_filters( 'euzoom_rate_limit', 90 ),
		'euz_rl_all_' . $win                                => (int) apply_filters( 'euzoom_rate_limit_site', 600 ),
	);
	$ok = true;
	foreach ( $limits as $key => $max ) {
		$n = (int) get_transient( $key ) + 1;
		set_transient( $key, $n, 90 );
		if ( $n > $max ) { $ok = false; }
	}
	return $ok;
}

/** Send a raw (non-JSON) answer through the REST layer. */
function euzoom_raw_response( $body, $ctype ) {
	add_filter( 'rest_pre_serve_request', function ( $served ) use ( $body, $ctype ) {
		header( 'Content-Type: ' . $ctype );
		header( 'X-Content-Type-Options: nosniff' );
		header( 'Content-Disposition: attachment; filename="euzoom.txt"' );     // never rendered as a page
		echo $body; // phpcs:ignore WordPress.Security.EscapeOutput -- data passthrough, served as an attachment with nosniff
		return true;
	} );
	return new WP_REST_Response( null, 200 );
}

function euzoom_tap_proxy( WP_REST_Request $req ) {
	$endpoints = array(
		'simbad' => 'https://simbad.cds.unistra.fr/simbad/sim-tap/sync',
		'ned'    => 'https://ned.ipac.caltech.edu/tap/sync',
		'euclid' => 'https://eas.esac.esa.int/tap-server/tap/sync',
	);
	if ( ! euzoom_rate_ok() ) {
		$r = new WP_REST_Response( 'too many requests', 429 );
		$r->header( 'Retry-After', '30' );
		return $r;
	}
	$service = $req->get_param( 'service' );
	if ( $service === 'nedlookup' ) {
		$js = (string) $req->get_param( 'json' );
		$d  = json_decode( $js, true );
		if ( strlen( $js ) > 1000 || ! is_array( $d ) || ! isset( $d['name']['v'] ) || ! is_string( $d['name']['v'] ) || $d['name']['v'] === '' || strlen( $d['name']['v'] ) > 200 ) {
			return new WP_REST_Response( 'bad request', 400 );
		}
		$key  = 'euz_' . md5( 'lookup|' . $js );
		$json = get_transient( $key );
		if ( $json === false ) {
			$res = wp_remote_post( 'https://ned.ipac.caltech.edu/srs/ObjectLookup', array( 'timeout' => 20, 'body' => array( 'json' => $js ) ) );
			if ( is_wp_error( $res ) || wp_remote_retrieve_response_code( $res ) !== 200 ) { return new WP_REST_Response( 'upstream unavailable', 502 ); }
			$json = wp_remote_retrieve_body( $res );
			if ( strlen( $json ) <= 200000 ) { set_transient( $key, $json, DAY_IN_SECONDS ); }
		}
		return euzoom_raw_response( $json, 'application/json; charset=utf-8' );
	}
	$query = (string) $req->get_param( 'QUERY' );
	if ( ! isset( $endpoints[ $service ] ) || euzoom_check_adql( $service, $query ) !== null ) {
		return new WP_REST_Response( 'query not allowed', 400 );
	}
	$body = array( 'REQUEST' => 'doQuery', 'LANG' => 'ADQL', 'FORMAT' => 'csv', 'QUERY' => $query, 'MAXREC' => euzoom_max_rec( $req->get_param( 'MAXREC' ) ) );

	$key = 'euz_' . md5( $service . '|' . wp_json_encode( $body ) );
	$csv = get_transient( $key );
	if ( $csv === false ) {
		$res = wp_remote_post( $endpoints[ $service ], array( 'timeout' => 20, 'body' => $body, 'headers' => array( 'Accept' => 'text/csv' ) ) );
		if ( is_wp_error( $res ) ) { return new WP_REST_Response( 'upstream unavailable', 502 ); }
		$code = wp_remote_retrieve_response_code( $res );
		$csv  = wp_remote_retrieve_body( $res );
		if ( $code !== 200 ) { return new WP_REST_Response( 'upstream HTTP ' . $code, $code === 400 ? 400 : 502 ); }
		if ( strlen( $csv ) <= 1000000 ) { set_transient( $key, $csv, DAY_IN_SECONDS ); }      // big answers are not stored: the database is not a file cache
	}
	return euzoom_raw_response( $csv, 'text/csv; charset=utf-8' );
}

/* ---- Settings page: list datasets found in uploads/euzoom ---- */
add_action( 'admin_menu', function () {
	add_options_page( 'EuZoom', 'EuZoom', 'manage_options', 'euzoom', 'euzoom_settings_page' );
} );
add_action( 'admin_init', function () {
	register_setting( 'euzoom', 'euzoom_src_hosts', array( 'type' => 'string', 'default' => '', 'sanitize_callback' => function ( $v ) {
		$h = array_filter( preg_split( '/[\s,]+/', strtolower( (string) $v ), -1, PREG_SPLIT_NO_EMPTY ), function ( $x ) { return (bool) preg_match( '/^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$/', $x ); } );
		return implode( "\n", array_unique( $h ) );
	} ) );
	register_setting( 'euzoom', 'euzoom_proxy_first', array( 'type' => 'string', 'sanitize_callback' => function ( $v ) { return $v === '1' ? '1' : '0'; }, 'default' => '1' ) );
} );
function euzoom_settings_page() {
	if ( ! current_user_can( 'manage_options' ) ) { return; }
	$up = euzoom_uploads();
	echo '<div class="wrap"><h1>EuZoom</h1>';
	echo '<form method="post" action="options.php">'; settings_fields( 'euzoom' );
	echo '<p><label><input type="checkbox" name="euzoom_proxy_first" value="1" ' . checked( get_option( 'euzoom_proxy_first', '1' ), '1', false ) . '> Query SIMBAD/NED through this server (cached, no CORS issues). Untick to let visitors\' browsers query them directly.</label></p>';
	echo '<p><label for="euzoom_src_hosts"><strong>Other hosts allowed in <code>src="..."</code></strong> (one per line; this site is always allowed). Anyone who can edit posts can write <code>[euzoom src="..."]</code>, so keep this list to servers you control.</label><br>';
	echo '<textarea id="euzoom_src_hosts" name="euzoom_src_hosts" rows="3" cols="50" class="code">' . esc_textarea( (string) get_option( 'euzoom_src_hosts', '' ) ) . '</textarea></p>';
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
