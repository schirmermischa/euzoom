<?php
// Runs the plugin's PHP functions against minimal WordPress stubs (no WordPress needed). Prints "ok" lines or exits 1.
define( 'ABSPATH', '/' ); define( 'DAY_IN_SECONDS', 86400 );
$GLOBALS['t'] = array(); $GLOBALS['opt'] = array(); $GLOBALS['up'] = array(); $GLOBALS['filters'] = array(); $GLOBALS['ip'] = '1.2.3.4'; $GLOBALS['bigbody'] = null;
function plugin_dir_url( $f ) { return 'https://example.org/wp-content/plugins/euzoom/'; }
function add_action() {} function add_shortcode() {} function register_block_type() {} function wp_register_script() {} function wp_enqueue_script() {}
function add_filter( $n, $cb ) { $GLOBALS['filters'][ $n ][] = $cb; }
function apply_filters( $n, $v ) { return $v; }
function get_transient( $k ) { return $GLOBALS['t'][ $k ] ?? false; }
function set_transient( $k, $v, $e = 0 ) { $GLOBALS['t'][ $k ] = $v; return true; }
function get_option( $k, $d = false ) { return $GLOBALS['opt'][ $k ] ?? $d; }
function wp_unslash( $v ) { return $v; }
function wp_parse_url( $u, $c = -1 ) { return parse_url( $u, $c ); }
function home_url() { return 'https://example.org'; } function site_url() { return 'https://example.org/wp'; }
function esc_url_raw( $u ) { return preg_match( '#^(https?://|/)#i', $u ) ? $u : ''; }
function esc_attr( $v ) { return htmlspecialchars( $v, ENT_QUOTES ); }
function rest_url( $p ) { return 'https://example.org/wp-json/' . $p; }
function trailingslashit( $s ) { return rtrim( $s, '/' ) . '/'; }
function wp_get_upload_dir() { return array( 'baseurl' => 'https://example.org/wp-content/uploads', 'basedir' => '/tmp/up' ); }
function shortcode_atts( $d, $a ) { return array_merge( $d, array_intersect_key( (array) $a, $d ) ); }
function wp_json_encode( $v ) { return json_encode( $v ); }
function is_wp_error( $r ) { return is_array( $r ) && isset( $r['error'] ); }
function wp_remote_post( $url, $args ) { $GLOBALS['up'][] = array( $url, $args ); return $GLOBALS['next'] ?? array( 'code' => 200, 'body' => 'a,b' . "\n" . '1,2' . "\n" ); }
function wp_remote_retrieve_response_code( $r ) { return $r['code']; } function wp_remote_retrieve_body( $r ) { return $r['body']; }
class WP_REST_Response { public $data; public $status; public $h = array(); function __construct( $d = null, $s = 200 ) { $this->data = $d; $this->status = $s; } function header( $k, $v ) { $this->h[ $k ] = $v; } }
class WP_REST_Request { private $p; function __construct( $p ) { $this->p = $p; } function get_param( $k ) { return $this->p[ $k ] ?? null; } }
function euzoom_test_remote_addr() {}
$_SERVER['REMOTE_ADDR'] = '1.2.3.4';
require $argv[1] . '/euzoom.php';

$bad = 0;
function check( $name, $cond ) { global $bad; if ( $cond ) { echo "ok   $name\n"; } else { $bad++; echo "FAIL $name\n"; } }
function served( $resp ) {                       // run the raw-output filter registered by the proxy and return what it echoes
	$cb = array_pop( $GLOBALS['filters']['rest_pre_serve_request'] ); ob_start(); @$cb( false ); return ob_get_clean();
}
$cone = "WHERE CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', 1, 2, 0.1)) = 1";

// src allow-list
check( 'relative src', euzoom_src_allowed( '/tiles/x/' ) );
check( 'same host', euzoom_src_allowed( 'https://example.org/t/' ) && euzoom_src_allowed( 'https://EXAMPLE.org/t/' ) );
check( 'foreign host refused', ! euzoom_src_allowed( 'https://evil.test/t/' ) );
check( 'protocol-relative refused', ! euzoom_src_allowed( '//evil.test/t/' ) );
check( 'javascript/ftp/data refused', ! euzoom_src_allowed( 'javascript:alert(1)' ) && ! euzoom_src_allowed( 'ftp://example.org/x' ) && ! euzoom_src_allowed( 'data:text/html,x' ) );
check( 'look-alike host refused', ! euzoom_src_allowed( 'https://example.org.evil.test/t/' ) && ! euzoom_src_allowed( 'https://evil.test/example.org/' ) );
$GLOBALS['opt']['euzoom_src_hosts'] = "tiles.mysite.org\ncdn.example.net";
check( 'listed host allowed', euzoom_src_allowed( 'https://tiles.mysite.org/a/' ) && ! euzoom_src_allowed( 'https://other.mysite.org/a/' ) );
$h = euzoom_render( array( 'src' => 'https://evil.test/t/' ) );
check( 'shortcode refuses foreign src', strpos( $h, 'euzoom-error' ) !== false && strpos( $h, 'data-src' ) === false );
$h = euzoom_render( array( 'name' => 'TILE1', 'title' => '"><script>x</script>' ) );
check( 'shortcode name ok, title escaped', strpos( $h, 'data-src="https://example.org/wp-content/uploads/euzoom/TILE1/"' ) !== false && strpos( $h, '<script>' ) === false );

// proxy: validation
foreach ( array( 'SELECT * FROM basic', "SELECT main_id FROM basic $cone; DROP TABLE x", 'SELECT 1' ) as $i => $q ) {
	$r = euzoom_tap_proxy( new WP_REST_Request( array( 'service' => 'simbad', 'QUERY' => $q ) ) );
	check( "refused query $i", $r->status === 400 && $r->data === 'query not allowed' );
}
check( 'nothing sent upstream so far', count( $GLOBALS['up'] ) === 0 );
// proxy: forwarding, MAXREC, cache
$q = "SELECT TOP 10 main_id FROM basic $cone";
$r = euzoom_tap_proxy( new WP_REST_Request( array( 'service' => 'simbad', 'QUERY' => $q, 'MAXREC' => '99999999' ) ) );
check( 'valid query served', $r->status === 200 && served( $r ) === "a,b\n1,2\n" );
check( 'upstream: right host, MAXREC capped, short timeout', $GLOBALS['up'][0][0] === 'https://simbad.cds.unistra.fr/simbad/sim-tap/sync' && $GLOBALS['up'][0][1]['body']['MAXREC'] === 20000 && $GLOBALS['up'][0][1]['timeout'] <= 20 );
$r = euzoom_tap_proxy( new WP_REST_Request( array( 'service' => 'simbad', 'QUERY' => $q, 'MAXREC' => '99999999' ) ) );
check( 'second identical query is cached', count( $GLOBALS['up'] ) === 1 && $r->status === 200 );
served( $r );
$r = euzoom_tap_proxy( new WP_REST_Request( array( 'service' => 'simbad', 'QUERY' => "SELECT TOP 11 main_id FROM basic $cone" ) ) );   // no MAXREC: forced anyway
check( 'MAXREC forced when absent', ( $GLOBALS['up'][1][1]['body']['MAXREC'] ?? null ) === 20000 ); served( $r );
$GLOBALS['next'] = array( 'code' => 200, 'body' => str_repeat( 'x', 1000001 ) );
$nq = "SELECT prefname FROM objdir WHERE CONTAINS(POINT('J2000', ra, dec), CIRCLE('J2000', 1, 2, 0.1)) = 1";
$r = euzoom_tap_proxy( new WP_REST_Request( array( 'service' => 'ned', 'QUERY' => $nq ) ) );
$key = 'euz_' . md5( 'ned|' . json_encode( array( 'REQUEST' => 'doQuery', 'LANG' => 'ADQL', 'FORMAT' => 'csv', 'QUERY' => $nq, 'MAXREC' => 20000 ) ) );
check( 'big answer served but not stored', strlen( served( $r ) ) === 1000001 && ! isset( $GLOBALS['t'][ $key ] ) );
// upstream errors are generic
$GLOBALS['next'] = array( 'error' => 'cURL error 6: Could not resolve host: internal-proxy.corp.local' );
$r = euzoom_tap_proxy( new WP_REST_Request( array( 'service' => 'euclid', 'QUERY' => "SELECT TOP 5 object_id FROM dr1.mer_catalogue_wide_survey WHERE 1=CONTAINS(POINT('ICRS', right_ascension, declination), CIRCLE('ICRS', 1, 2, 0.1))" ) ) );
check( 'upstream error text not leaked', $r->status === 502 && $r->data === 'upstream unavailable' );
unset( $GLOBALS['next'] );
// nedlookup
$r = euzoom_tap_proxy( new WP_REST_Request( array( 'service' => 'nedlookup', 'json' => '{"name":{"v":"M 31"}}' ) ) ); check( 'nedlookup ok', $r->status === 200 ); served( $r );
$r = euzoom_tap_proxy( new WP_REST_Request( array( 'service' => 'nedlookup', 'json' => '{"name":{"v":5}}' ) ) ); check( 'nedlookup bad json', $r->status === 400 );

// rate limit: 90 per minute and client, then 429; another client is not affected
$GLOBALS['t'] = array(); $ok = 0;
for ( $i = 0; $i < 120; $i++ ) { if ( euzoom_rate_ok() ) { $ok++; } }
check( 'per-client limit (90/min)', $ok === 90 );
$r = euzoom_tap_proxy( new WP_REST_Request( array( 'service' => 'simbad', 'QUERY' => $q ) ) );
check( '429 with Retry-After', $r->status === 429 && isset( $r->h['Retry-After'] ) );
$_SERVER['REMOTE_ADDR'] = '5.6.7.8'; check( 'other client unaffected', euzoom_rate_ok() );
$GLOBALS['t'] = array(); $ok = 0;
for ( $i = 0; $i < 700; $i++ ) { $_SERVER['REMOTE_ADDR'] = '10.0.' . intdiv( $i, 200 ) . '.' . ( $i % 200 ); if ( euzoom_rate_ok() ) { $ok++; } }
check( 'site-wide limit (600/min)', $ok === 600 );
echo $bad ? "$bad FAILED\n" : "all ok\n"; exit( $bad ? 1 : 0 );
